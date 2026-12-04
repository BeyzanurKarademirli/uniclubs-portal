# KVKK veri envanteri ve uygulama karşılaştırması

**Kapsam:** PDF §13 "KVKK veri envanteri" (s. 30), NFR-05, NFR-15, risk R15 (s. 41, sorumlu Dilara). **Kod tabanı:** `main` 6031e1b (4 Aralık 2026).

Bu belge teknik bir envanterdir, hukuki görüş değildir. PDF'in de belirttiği gibi canlı kullanımdan önce kurumun KVKK sorumlusuyla gözden geçirilmelidir.

## 1. Envanter: doküman ve kod

| Veri | Nerede (model) | Amaç | Kim görür (kodda) | Saklama (doküman) | Saklama (kodda) |
|---|---|---|---|---|---|
| Ad soyad, e-posta | `users.email`, `students.full_name/email` | Hesap, bildirim, sertifika | Kendisi; sertifika doğrulamada yalnız ad; proje ekibi sahibinin e-postası yalnız ekip üyelerine (FR-31, `teams/service.py`) | Hesap süresince | Hesap silinince anonimleşir (`auth/service.py > close_account`) ✅ |
| Öğrenci no, bölüm, fakülte, sınıf | `students.student_id/department/faculty/grade/year` | Kayıt eşleştirme, profil | Kendisi, sistem yöneticisi. Kulüp yöneticisi kayıt listesinde ad + bölüm görür, öğrenci numarası **yanıtta yok**; numarayla arama yapılabiliyor (`GET /events/{id}/registrations?q=`) | Hesap süresince | Hesap silinince boşaltılır ✅ |
| Mesajlar | `messages` | Kulüple iletişim | Gönderen ve kulübün güncel yöneticisi (ADR-013) | 1 yıl | `prune_notifications --all` 365 gün ✅ (komutun zamanlanması gerekir, §2-1). Hesap silinince gönderen adı "Silinmiş Kullanıcı" ✅ |
| Yoklama, puan | `registrations`, `event_ratings` | Sertifika, analitik | Kendisi; kulüp yöneticisi toplu (M21 analitik, M23 dışa aktarma e-posta/öğrenci no içermez) | Hesap süresince | Hesap silinince geçmiş katılım adsız kalır ✅. Puan **yorumları** herkese açık ve adsız; silinmez (§2-4) |
| Audit log | `audit_logs` | Denetim | Sistem yöneticisi | 1 yıl | `--all` ile 365 gün ✅. Hedefi ad yerine `user=<id>` ile yazar (veri minimizasyonu) ✅. **İstemci IP'si de tutulur** (envanterde yok, §2-3) |
| Bildirimler | `notifications` | Bilgilendirme | Yalnız sahibi | 90 gün | Yalnız **okunmuş** olanlar 90 günde silinir; okunmamışlar kalır (ADR-015 Proposed, §2-2). Hesap silinince tümü silinir ✅ |
| Sertifika PDF'leri | `media/` | Sertifika indirme | Kendisi | Hesap süresince | Hesap silinince adlı PDF diskten silinir ✅ |

**Envanterde olmayan, kodda bulunan veriler:**

| Veri | Nerede | Amaç | Saklama (kodda) |
|---|---|---|---|
| Giriş denemeleri (e-posta, IP, zaman) | `login_attempts` | Kaba kuvvet koruması (M25) | 24 saat ✅ |
| Parola sıfırlama jetonu (yalnız özet) | `password_reset_tokens` | Parola sıfırlama | Süresi dolunca 1 gün içinde silinir ✅ |
| Hız sınırı sayaçları (IP / kullanıcı kimliği) | Süreç belleği | M13/M15/M25 kotaları | Pencere süresince, diske yazılmaz ✅ |
| Sohbet mesajı | Kalıcı değil | M15 | Veritabanına ve günlüğe yazılmaz ✅. **`GROQ_API_KEY` tanımlanırsa mesaj Groq'a (yurt dışı) gönderilir** (§2-5) |

## 2. Tespit edilen açıklar

1. **Saklama komutu zamanlanmıyor.** Uygulama içi bakım döngüsü (`app/jobs.py`) yalnız etkinlik durumu ve sertifikaları işliyor; `cli.prune_notifications` (bildirim 90 gün, `--all` ile mesaj/audit 1 yıl) ayrı bir günlük zamanlayıcıya bağlı (`backend/NOTES.md`). README "ayrı bir zamanlayıcı gerekmez" diyor; saklama süreleri için bu doğru değil. Demo/üretim kurulumunda günlük cron gerekir: `python -m cli.prune_notifications --all`. *Karar: zamanlayıcı sahipliği ADR-015'te açık; Meryem'in alanı.*
2. **Okunmamış bildirimler süresiz kalıyor.** Doküman 90 gün diyor; kod yalnız okunmuşları siliyor. ADR-015 bu farkı kapatmayı öneriyor, karar Meryem'de.
3. **Audit log IP adresi tutuyor.** IP kişisel veri sayılır; envantere eklenmeli. Önerilen saklama: audit log ile aynı (1 yıl). Kod değişikliği gerekmez.
4. **Puan yorumları hesap silinince kalıyor.** Yorumlar adsız gösteriliyor, ama serbest metin kişisel bilgi içerebilir. Seçenek: hesap silinince yorum metnini boşaltıp puanı korumak (analitik bozulmaz). *Karar: ekip (Meryem'in M11 alanı).*
5. **Sohbet dış aktarımı.** M15 canlıya alınırsa kullanıcı metni Groq'a gider. Gerekenler: aydınlatma metninde belirtmek, sohbet penceresinde "kişisel bilgi yazmayın" uyarısı (Beyza), ADR-014 kabulü.
6. **Aydınlatma metni yok.** PDF "kayıt ekranında bağlantı olarak verilir" diyor; ön yüzde bağlantı ve metin yok. Taslak aşağıda (§3); bağlantı Beyza'nın alanı.

## 3. Aydınlatma metni taslağı (kurum onayına sunulmak üzere)

> **UniClubs Portal Kişisel Verilerin İşlenmesine İlişkin Aydınlatma Metni (TASLAK)**
>
> **Veri sorumlusu:** [Kurum adı ve iletişim bilgisi kurum tarafından doldurulacak].
>
> **İşlenen veriler:** ad soyad, e-posta, öğrenci numarası, bölüm, fakülte, sınıf; kulüp üyelikleri, etkinlik kayıtları, yoklama ve puanlar; kulübe gönderilen mesajlar; uygulama içi bildirimler; güvenlik amacıyla giriş denemeleri ve işlem kayıtlarındaki IP adresi.
>
> **Amaçlar:** hesabın oluşturulması ve yönetimi, kulüp ve etkinlik işlemleri, katılım sertifikası üretimi ve doğrulanması, kulüplere toplu (kişiyi tanımlamayan) istatistik sunulması, bilgi güvenliği ve kötüye kullanımın önlenmesi.
>
> **Aktarım:** Veriler üçüncü kişilere satılmaz. Kulüp yöneticisi yalnız kendi kulübünün kayıt ve üyelik bilgilerini görür. Sohbet asistanı etkinse, sohbet penceresine yazılan metin yanıt üretilmesi için Groq Inc. (ABD) hizmetine iletilir ve portalda saklanmaz. [E-posta bildirimleri için kullanılan sağlayıcı kurum tarafından belirtilecek.]
>
> **Saklama:** hesap verileri hesap süresince; mesajlar ve işlem kayıtları 1 yıl; bildirimler 90 gün; giriş denemeleri 24 saat. Hesap silindiğinde kişisel veriler anonimleştirilir; sertifika doğrulama kaydı ad içermeden kalır.
>
> **Haklarınız:** KVKK m.11 kapsamındaki haklarınızı [başvuru kanalı] üzerinden kullanabilirsiniz. Profil bilgilerinizi uygulamadan düzenleyebilir ve hesabınızı silebilirsiniz.

## 4. Sonraki adımlar ve sahipleri

| Adım | Sahip | Durum |
|---|---|---|
| Envanteri ve aydınlatma taslağını kurum KVKK sorumlusuna göndermek | Dilara | Açık |
| Günlük `prune_notifications --all` zamanlaması | Meryem (ADR-015) / dağıtımı yapan | Açık |
| Okunmamış bildirim 90 gün kararı | Meryem (ADR-015) | Proposed |
| Hesap silinince puan yorumunun boşaltılması | Ekip kararı, Meryem (M11) | Öneri |
| Kayıt ekranında aydınlatma bağlantısı, sohbet uyarısı | Beyza | Öneri |
| Sohbetin canlıya alınması | Ekip (ADR-014) | Karar bekliyor |
