# Ön yüz entegrasyon rehberi (M13.1, M13.2, M15, M18, M21, M22, M23)

Bu uçların backend'i `main`'de hazır, ekranları bekliyor. Tipler `frontend/src/api/schema.d.ts` içinde üretilmiş durumda; istekler mevcut `api/client.ts` (`openapi-fetch` + `unwrap()`) ile yapılır. Çerezli yazma isteklerine istemci `X-CSRF-Token`'ı zaten ekler. Tüm hatalar ortak `{code, message, details}` gövdesiyle gelir ve mevcut `apiErrors` çevirileri yeterlidir. Zaman damgaları saat dilimsiz UTC'dir: `utils/format.ts > parseUtc / formatDateTime / formatDate`.

Kaynak: Codex'in modül teslim notları (`Beyza-*-API.md`), `backend/openapi.json` ile karşılaştırılarak derlendi.

| Modül | Uç | Rota / ekran | PR |
|---|---|---|---|
| M13.1 mesajlar | `POST /clubs/{club_id}/messages`, `GET /messages`, `POST /messages/{id}/reply`, `PATCH /messages/{id}/read` | `/messages`, `/club-admin/messages` | #34 |
| M13.2 şikâyet ve moderasyon | `POST /messages/{id}/report`, `GET /admin/message-reports`, `POST /admin/message-reports/{id}/review`, `POST /admin/message-reports/{id}/resolve` | mesaj zincirinde "Şikâyet et", sistem panelinde şikâyet listesi | bu PR |
| M15 sohbet | `POST /chat/csrf`, `POST /chat` | yüzen pencere | #39 |
| M18 takvim | `GET /events/{event_id}/calendar.ics` | etkinlik detayı | #36 |
| M21 analitik | `GET /clubs/{club_id}/analytics` | `/club-admin/analytics` | #37 |
| M22 rozetler | `GET /students/me/badges` | profil | #40 |
| M23 dışa aktarma | `GET /clubs/{club_id}/export/{kind}.{format}` | `/club-admin/analytics` | #38 |

Tüm yollar `/api/v1` önekiyle.

## M13.1 mesajlar

- Gönderim ve yanıt gövdesi `{"content": "..."}`; kırpıldıktan sonra 1–1000 karakter. Yanıt 201 `MessageOut`: `id, receiver_club_id, parent_id (ana mesajda null), sender_name, content, sent_at, is_read, is_hidden`. `is_hidden: true` ise `content` boş gelir; ekran "Bu mesaj gizlendi" gösterir.
- `GET /messages`: `scope=sent` (varsayılan, kendi başlattığı konuşmalar) veya `scope=inbox` (kulüp yöneticisinin gelen kutusu; sistem yöneticisi rolü tek başına açmaz). `page` (1), `size` (20, en çok 100). `thread_id={ana_id}` verilince `thread` ana mesajı, `items` yanıtları döner. `unread` sayfadan bağımsız okunmamış sayısıdır; GET okundu yapmaz.
- Boş kutu: `{"items":[],"total":0,"page":1,"size":20,"unread":0,"thread":null}`.
- Bildirim bağlantısı `/messages?t={ana_id}` → `scope=sent&thread_id=...` ile iste.
- `PATCH .../read` gövdesiz, tekrarlanabilir. Yeni mesaj/yanıt için kulüp etkin ve onaylı olmalı; geçmişe erişim sürer.
- Yönetici devrinde gelen kutusu yeni yöneticiye geçer.
- Hatalar: 401 oturum akışı · 403 `csrf_failed` · 404 `not_found` (erişilemeyen konuşma için de; önceki metni temizle) · 422 alan hatası · 429 `rate_limit_exceeded` (5/dk, `Retry-After` kadar beklet) · 503 `rate_limiter_unavailable` (taslağı koru).
- Ekran: etiketli textarea + karakter sayacı, istek sürerken gönder düğmesi kapalı, metin React metin düğümü olarak (HTML değil).

## M13.2 şikâyet ve moderasyon

Mesaj ekranı (M13.1) hazır olduktan sonra eklenir. Karar: [ADR-013](adr/ADR-013-mesaj-gizliligi-ve-moderasyon.md).

- **Şikâyet et** (öğrenci veya kulüp yöneticisi): `POST /messages/{id}/report`, gövde isteğe bağlı `{"reason": "..."}` (en çok 300 karakter). Yalnız konuşmanın tarafı, karşı tarafın mesajını şikâyet edebilir. 201 `MessageReportOut` (`id, message_id, status, reason, created_at, resolved_at`; içerik yok). Hatalar: 403 `forbidden` (kendi mesajı) · 404 `not_found` (görmediği mesaj) · 409 `duplicate_request` (aynı mesajı ikinci kez) · 429 `rate_limit_exceeded` (mesaj yazma kotası, 5/dk).
- **Sistem paneli, şikâyet listesi** (admin): `GET /admin/message-reports?status=open|hidden|dismissed` (varsayılan `open`), sayfalı. Listede mesaj içeriği yok.
- **İncele** (admin): `POST /admin/message-reports/{id}/review` yalnız şikâyet edilen mesajı (`message.content`, `sender_name`, `sent_at`) döndürür ve erişimi audit log'a yazar. POST olduğu için düğmeyle tetiklenmeli, sayfa açılışında otomatik çağrılmamalı.
- **Sonuçlandır** (admin): `POST /admin/message-reports/{id}/resolve`, gövde `{"action": "hide"}` (mesajı gizler, aynı mesajdaki açık şikâyetleri kapatır) veya `{"action": "dismiss"}` (yalnız bu şikâyeti kapatır). 409 `already_decided` (zaten sonuçlanmış).

## M15 sohbet

- **`GROQ_API_KEY` tanımlı değilse (varsayılan) her sohbet isteği 503 `internal_error` döner.** Ekran bunu "Sohbet asistanı şu anda kullanılamıyor" olarak göstermeli. Groq sağlayıcısı #44 ile geliyor; canlıya alma kararı ADR-014 ile verildi (Accepted, 5 Aralık 2026; demo kapsamı). Groq hatası veya 8 sn'yi aşan yanıt da aynı 503'ü verir.
- Ziyaretçi: önce `POST /chat/csrf` (aynı köken) → `{csrf_token, expires_in: 900}` ve `chat_csrf` HttpOnly çerezi. Sonra `POST /chat` `{"message": "..."}`, `X-CSRF-Token: <csrf_token>`, `credentials: "include"`. Jetonu bellekte tut, süresi bitince yeniden al.
- Oturumlu kullanıcı: mevcut oturum CSRF'i kullanılır; ziyaretçi jetonu kabul edilmez.
- Başarı `{"reply": "..."}` (düz metin). 422 boş veya 500 karakterden uzun · 403 Origin/CSRF · 429 `Retry-After` · 503 kapalı/kota. Sohbet metni saklanmaz.

## M18 .ics indirme

- Aynı kökenli `<a href="/api/v1/events/{id}/calendar.ics">`; JSON çözümleme yok, tarayıcı indirir (`text/calendar`, `event-{id}.ics`).
- Onaylı, herkese açık etkinlikte oturumsuz çalışır. Taslak, pasif kulüp veya bulunmayan etkinlikte 404, bu yüzden taslakta bağlantı gösterme.
- Saatler dosyada UTC (`14:00` İstanbul, 90 dk → `110000Z–123000Z`). Mevcut Google Takvim bağlantısı değişmez.

## M21 analitik

- Kulüp yöneticisi kendi kulübünü, sistem yöneticisi herhangi birini okur. `date_from`, `date_to` isteğe bağlı `YYYY-MM-DD`, iki uç dahil, etkinliğin Türkiye günü. Ters/geçersiz aralık 422 · 401 · 403 · 404.
- Alanlar: `event_count`, `registered_count`, `attended_count`, `completed_registered_count`, `no_show_count`, `no_show_rate` (0–1, payda yoksa `null`), `monthly_trend` (yalnız etkinlik olan aylar, `YYYY-MM` artan; boş ayları grafik doldurur), `rating_distribution` (her zaman 1–5 beş kutu), `rating_count`, `average_rating` (puan yoksa `null`), `waitlist` (`waiting_count`, `promoted_count`, `left_count`, `promotion_rate`).
- Bekleme rakamları "yaşam boyu işlem" diye etiketlenmemeli.

## M22 rozetler

```ts
const badges = await api
  .GET("/api/v1/students/me/badges", { params: { query: { page: 1, size: 20 } } })
  .then(unwrap);
```

- `{items, total, page, size}`, en yeni önce. Öğe: `code, name, description, icon (katalog anahtarı, simge eşlemesi ekranda), awarded_at (UTC)`.
- Kodlar: `first_step` (1 katılım), `regular` (5), `campus_star` (10), `critic` (ilk puan), `team_spirit` (proje ekibine kabul).
- 401 · 403 `no_student_profile` · 422 sayfalama. Yönetici rolündeki hesap kendi öğrenci profili varsa kendi rozetlerini görür.

## M23 dışa aktarma

- `GET /clubs/{club_id}/export/{kind}.{format}`; `kind`: `members | registrations | attendance`, `format`: `csv | xlsx`. İsteğe bağlı `date_from`, `date_to` (Türkiye günü, iki uç dahil).
- Aynı kökenli bağlantı yeterli (dosya adı `club-{id}-{kind}.{format}`). Fetch kullanılırsa başarı Blob, 4xx ortak JSON hata gövdesi.
- Boş aralıkta başlıklı boş dosya döner. Dosyalarda e-posta ve öğrenci numarası yoktur. 401 · 403 (başka kulüp) · 404 · 422.

## Hesap ve oturum (fix/meryem-guvenlik-r4: D-022, D-023, D-025; ekranlar bu dalda yapıldı)

- **Kayıt** `POST /auth/register`: `EMAIL_VERIFICATION_REQUIRED=false` (demo) iken eskisi gibi `201 UserOut` / `409 duplicate_user`. `true` iken HER durumda `202 {status: "verification_sent", message}`; ön yüz girişi denemez, "Check your email" ekranı gösterir (`AuthContext.register` → `"verification_sent"`).
- **Doğrulama** `/verify-email?token=` sayfası (`pages/VerifyEmailPage.tsx`): jeton düğmeyle `POST /auth/verify-email/confirm {token}`; `400 invalid_verification_token`, `409 duplicate_email`. Jetonsuz açılırsa `POST /auth/verify-email/resend {email}` (her durumda `202 {status:"ok"}`).
- **Giriş** doğru parolada doğrulanmamış hesap `403 email_not_verified` (yanlış parolada her zaman `401`); giriş ekranı yeniden gönder bağlantısı gösterir.
- **Profil**: `ProfileOut.pending_email` (doğrulama açıkken onay bekleyen yeni adres); `PATCH /users/me` e-posta değişiminde adres hemen değişmez.
- **Çıkış** `POST /auth/logout` artık yalnız BU cihazı kapatır; `POST /auth/logout-all` (oturum + CSRF) tüm cihazları kapatır, profilde "Sign out of all devices".
- **Puan yorumu** `RatingOut.rated_at` (tam zaman) kaldırıldı → `rated_on` (Türkiye günü, `YYYY-MM-DD`); `utils/format.ts > formatDay` ile gösterilir.
- **Etkinlik kilidi**: yoklaması/sertifikası olan etkinlikte `PATCH /events/{id}` başlık/tarih/saat/süre için `409 event_locked` aynen. Yalnız sistem yöneticisi `override_reason` (10–500 karakter) ile düzeltebilir; şu an ekranı yok (API/Swagger), istenirse sistem paneline eklenebilir (Beyza).

## fix/meryem-guvenlik-r6 (10-dusman-r4) — ön yüze etkisi

- **Kayıt (doğrulama açıkken)**: `202` yanıtı aynı, ama hesap artık arka plan göndericisinde açılır (istek yalnız iş satırı yazar). Yanıttan hemen sonraki birkaç yüz ms içinde giriş denemesi `401` alabilir; ekran zaten "Check your email" gösterdiği için akış değişmez.
- **Çıkış**: açık oturumda `X-CSRF-Token` eksik/yanlışsa `POST /auth/logout` artık `403 csrf_failed` döner ve çerezler silinmez (başka siteden zorla çıkış yok). `api/client.ts` başlığı zaten gönderiyor; oturum zaten geçersizse çerezler eskisi gibi temizlenir (`204`).
- **Yeni hata kodları** (`en.json > apiErrors` eklendi): `409 attendance_recorded` (yoklaması alınmış kaydın iptali), `422 override_future_date` (sistem yöneticisi override'ı yoklamalı etkinliği geleceğe taşıyamaz). `override_reason` artık normalize edilir; yalnız noktalama/görünmez karakter `422 validation_error`.
- **Sertifika doğrulama**: başlamamış etkinliğin sertifikası `404` (normal kullanımda oluşmaz).
- **Puan yorumları** sırası: gün (yeni önce) → puan → yorum; gün içi zaman sırası yok.
- **E-posta değişimi postası** yeni adrese ayrı metinle gider; `/verify-email` sayfası aynı. İstenirse onay sayfası etkilenecek hesabı maskeli gösterebilir (backend'de bunun için uç yok; öneri).

## Genel

- PostgreSQL kurulumunda sunucu yoğunsa herhangi bir API ucu 503 `server_busy` + `Retry-After` dönebilir (#42). `api/client.ts > busyRetry` okuma isteklerini (GET/HEAD) Retry-After kadar (en çok 5 sn) bekleyip bir kez yeniden dener; yazma isteklerinde `apiErrors.server_busy` çevirisi gösterilir.
- Her ekran için 320–375 px önce, 44 px dokunma alanı, `role="alert"` / `status` kuralları (CLAUDE.md) geçerli.
