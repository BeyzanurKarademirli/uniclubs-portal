# KVKK veri envanteri ve uygulama karşılaştırması

**Kapsam:** PDF §13 "KVKK veri envanteri" (s. 30), NFR-05, NFR-15, risk R15 (s. 41, sorumlu Dilara). **Kod tabanı:** `main` 6031e1b (4 Aralık 2026).

Bu belge teknik bir envanterdir, hukuki görüş değildir. UniClubs bir ders projesidir (ekip kararı, 4 Aralık 2026); gerçek kullanıcılara açılırsa kurumun KVKK sorumlusuyla gözden geçirilmelidir.

## 1. Envanter: doküman ve kod

| Veri | Nerede (model) | Amaç | Kim görür (kodda) | Saklama (doküman) | Saklama (kodda) |
|---|---|---|---|---|---|
| Ad soyad, e-posta | `users.email`, `students.full_name/email` | Hesap, bildirim, sertifika | Kendisi; sertifika doğrulamada yalnız ad; proje ekibi sahibinin e-postası yalnız ekip üyelerine (FR-31, `teams/service.py`) | Hesap süresince | Hesap silinince anonimleşir (`auth/service.py > close_account`) ✅ |
| Öğrenci no, bölüm, fakülte, sınıf | `students.student_id/department/faculty/grade/year` | Kayıt eşleştirme, profil | Kendisi, sistem yöneticisi. Kulüp yöneticisi kayıt listesinde ad + bölüm görür, öğrenci numarası **yanıtta yok**; numarayla arama yapılabiliyor (`GET /events/{id}/registrations?q=`) | Hesap süresince | Hesap silinince boşaltılır ✅ |
| Mesajlar | `messages` | Kulüple iletişim | Gönderen ve kulübün güncel yöneticisi (ADR-013) | 1 yıl | 365 gün, uygulama içinde günlük (`app/periodic.py`) ✅. Hesap silinince gönderen adı "Silinmiş Kullanıcı" ve içerik "[Silinmiş kullanıcı mesajı]" ✅ (D-022). Açık şikâyeti olan mesajın içeriği inceleme için korunur; şikâyet sonuçlanınca günlük temizlik maskeler (`auth/repository.py > erase_closed_sender_messages`) |
| Mesaj şikâyetleri | `message_reports` | M13.2 moderasyon | Sistem yöneticisi; içerik yalnız inceleme isteğiyle ve audit kaydıyla | Mesajla birlikte (1 yıl) | Mesaj silinince birlikte silinir ✅ (ADR-013) |
| Yoklama, puan | `registrations`, `event_ratings` | Sertifika, analitik | Kendisi; kulüp yöneticisi toplu (M21 analitik, M23 dışa aktarma e-posta/öğrenci no içermez) | Hesap süresince | Hesap silinince geçmiş katılım adsız kalır ✅. Puan yorumları herkese açık ve adsız; yayımlanan zaman yalnız gün (`rated_on`, D-022) ✅; hesap silinince yorum metni boşaltılır, puan kalır ✅ |
| Audit log (işlem, hedef, istemci IP'si) | `audit_logs` | Denetim, güvenlik | Sistem yöneticisi | 1 yıl | 365 gün, uygulama içinde günlük ✅. Hedefi ad yerine `user=<id>` ile yazar (veri minimizasyonu) ✅ |
| Bildirimler | `notifications` | Bilgilendirme | Yalnız sahibi | 90 gün | Okunma durumundan bağımsız 90 gün, uygulama içinde günlük (ADR-015) ✅. Hesap silinince tümü silinir ✅ |
| Sertifika PDF'leri | `media/` | Sertifika indirme | Kendisi | Hesap süresince | Hesap silinince adlı PDF diskten silinir ✅ |

**Envanterde olmayan, kodda bulunan veriler:**

| Veri | Nerede | Amaç | Saklama (kodda) |
|---|---|---|---|
| Giriş denemeleri (e-posta, IP, zaman) | `login_attempts` | Kaba kuvvet koruması (M25) | 24 saat ✅ |
| Parola sıfırlama jetonu (yalnız özet) | `password_reset_tokens` | Parola sıfırlama | Süresi dolunca 1 gün içinde silinir ✅ |
| E-posta doğrulama jetonu (yalnız özet) ve bekleyen yeni adres | `email_verification_tokens`, `users.pending_email` | E-posta doğrulama (D-023) | Süresi dolunca 1 gün içinde silinir; doğrulanmamış ve HİÇ KULLANILMAMIŞ kayıt (iş verisi, canlı bağlantı, audit kaydı yok) 7 gün (`UNVERIFIED_ACCOUNT_DAYS`) sonra tümüyle silinir; yalnız `EMAIL_VERIFICATION_REQUIRED=true` iken (R4-X-001) ✅ |
| E-posta giden kutusu (alıcı, konu, gövde) ve hesap işleri | `email_outbox` | Postaların kaybolmadan gönderimi (D-027, ADR-016); kayıt/sıfırlama/yeniden gönder istekleri (`job:*`, R4-X-006) | Gövde gönderilince/iş işlenince ya da kalıcı hata olunca hemen boşaltılır; kayıt 7 gün (`EMAIL_OUTBOX_RETENTION_DAYS`) ✅. Kayıt işinin gövdesi işlenene kadar (normalde saniyeler) ad, öğrenci no ve parola ÖZETİ (bcrypt) taşır |
| İptal edilen oturum kimlikleri | `revoked_sessions` | Tek cihazdan çıkış (D-025) | Oturumun en uzun ömrü (12 sa) dolunca silinir ✅ |
| Hız sınırı sayaçları (IP / kullanıcı kimliği) | Süreç belleği | M13/M15/M25 kotaları | Pencere süresince, diske yazılmaz ✅ |
| Sohbet mesajı | Kalıcı değil | M15 | Veritabanına ve günlüğe yazılmaz ✅. **`GROQ_API_KEY` tanımlanırsa mesaj Groq'a (yurt dışı) gönderilir** (§2-5) |

## 2. Açıklar ve durumları

| # | Açık | Durum |
|---|---|---|
| 1 | Saklama komutu uygulama içinde zamanlanmıyordu; README "ayrı zamanlayıcı gerekmez" diyordu | **Giderildi** (`fix/kvkk-saklama`): bakım döngüsü günde bir `prune_notifications --all`, saatte bir `send_reminders` çalıştırır (`app/periodic.py`). Döngü kapalıysa cron gerekir (README). |
| 2 | Okunmamış bildirimler süresiz kalıyordu; doküman 90 gün diyor | **Giderildi**: okunma durumundan bağımsız 90 gün (tam eşik dahil). ADR-015'teki tekrar hatırlatma sorusu: hatırlatma yalnız 23–25 saat sonra başlayacak etkinliğe üretilir; 90 günlük kayıt silindiğinde aynı etkinliğe yeniden hatırlatma ancak etkinlik 90+ gün ileriye ertelenirse oluşur ve bu durumda istenen davranıştır. |
| 3 | Audit log IP adresi envanterde yoktu | **Giderildi**: envantere ve aydınlatma taslağına eklendi; saklama 1 yıl. |
| 4 | Hesap silinince puan yorumları kalıyordu | **Giderildi**: yorum metni boşaltılır, puan analitik için kalır. |
| 5 | Sohbet dış aktarımı (Groq) | Kapandı (5 Aralık 2026): ADR-014 Accepted, demo kapsamında. Aydınlatma metninde yer alıyor; sohbet penceresinde (#60) "kişisel bilgi yazmayın" uyarısı var; konuşma saklanmaz. |
| 7 | Hesap silinince mesaj içeriği 1 yıl kalıyordu; adsız yorumun tam zaman damgası yayımlanıyordu (D-022) | **Giderildi** (`fix/meryem-guvenlik-r4`): içerik maskelenir (açık şikâyette inceleme sonrası), yorumda yalnız gün. Açık: M23 dışa aktarma audit'i ve yorum şikâyeti (Dilara). |
| 6 | Aydınlatma metni ve kayıt ekranında bağlantı yok | Metin aşağıda (ekip kararı, 4 Aralık 2026: ders projesi, veri sorumlusu proje ekibi). Açık: kayıt ekranında bağlantı (Beyza). |

## 3. Aydınlatma metni (ders projesi)

> **UniClubs Portal Kişisel Verilerin İşlenmesine İlişkin Aydınlatma Metni**
>
> **Veri sorumlusu:** UniClubs Portal proje ekibi (Fırat Üniversitesi ders projesi). Portal bir ders projesidir; demoda gerçek kişisel veri yerine demo hesaplar kullanılır.
>
> **İşlenen veriler:** ad soyad, e-posta, öğrenci numarası, bölüm, fakülte, sınıf; kulüp üyelikleri, etkinlik kayıtları, yoklama ve puanlar; kulübe gönderilen mesajlar; uygulama içi bildirimler; güvenlik amacıyla giriş denemeleri ve işlem kayıtlarındaki IP adresi.
>
> **Amaçlar:** hesabın oluşturulması ve yönetimi, kulüp ve etkinlik işlemleri, katılım sertifikası üretimi ve doğrulanması, kulüplere toplu (kişiyi tanımlamayan) istatistik sunulması, bilgi güvenliği ve kötüye kullanımın önlenmesi.
>
> **Aktarım:** Veriler üçüncü kişilere satılmaz. Kulüp yöneticisi yalnız kendi kulübünün kayıt ve üyelik bilgilerini görür. Sohbet asistanı etkinse, sohbet penceresine yazılan metin yanıt üretilmesi için Groq Inc. (ABD) hizmetine iletilir ve portalda saklanmaz. E-posta bildirimleri, kurulumda tanımlanan e-posta sunucusu (SMTP) üzerinden gönderilir.
>
> **Saklama:** hesap verileri hesap süresince; mesajlar ve işlem kayıtları 1 yıl; bildirimler 90 gün; giriş denemeleri 24 saat; e-posta gönderim kayıtları 7 gün (ileti metni gönderilir gönderilmez silinir); doğrulanmamış kayıtlar 7 gün. Hesap silindiğinde kişisel veriler anonimleştirilir ve gönderdiğiniz mesajların içeriği silinir (yalnız incelemesi süren bir şikâyete konu mesaj, inceleme bitene kadar saklanır); sertifika doğrulama kaydı ad içermeden kalır.
>
> **Haklarınız:** KVKK m.11 kapsamındaki haklarınız için proje ekibine başvurabilirsiniz. Profil bilgilerinizi uygulamadan düzenleyebilir ve hesabınızı silebilirsiniz.

## 4. Sonraki adımlar ve sahipleri

| Adım | Sahip | Durum |
|---|---|---|
| Veri sorumlusunun belirlenmesi | Dilara | Karar verildi: ders projesi, veri sorumlusu proje ekibi (4 Aralık 2026) |
| Günlük saklama ve saatlik hatırlatma zamanlaması | Dilara | Giderildi (`fix/kvkk-saklama`) |
| Okunmamış bildirim 90 gün | Dilara uyguladı; ADR-015'in Accepted'e çekilmesi Meryem/ekip | Uygulandı, ADR onayı bekliyor |
| Hesap silinince puan yorumunun boşaltılması | Dilara | Giderildi |
| Kayıt ekranında aydınlatma bağlantısı, sohbet uyarısı | Beyza | Öneri |
| Sohbetin canlıya alınması | Ekip (ADR-014) | Karar bekliyor |
