# ADR-011: Bildirim e-postaları commit sonrası, işlem kancasıyla gönderilir

- **Durum:** Kabul edildi (2026-11-30); gönderim kısmı (thread havuzu) [ADR-016](ADR-016-eposta-dogrulama-ve-kalici-giden-kutusu.md)
  ile **yerine geçildi** (5 Aralık 2026): postalar aynı commit'te kalıcı giden kutusuna yazılır.
  "Rollback'te posta gitmez" kuralı aynen geçerli.
- **Yerine geçtiği karar:** ADR-007 "E-posta FastAPI `BackgroundTasks` ile gönderilir" → **Yerine geçildi**
- **Karar veren:** Meryem Tekeli (backend çekirdek), ekip onayıyla
- **İlgili:** FR-38–FR-41 (bildirimler), M20, `app/modules/notifications/service.py`, `app/core/mailer.py`

## Bağlam
ADR-007, e-postaların istek yanıtlandıktan sonra `BackgroundTasks` ile gönderilmesini öngörüyordu.
Uygulamada bildirim üreten yerler (bekleme listesinden kayda geçiş, etkinlik onayı/reddi, çekirdek ekip
kararı, ekip istekleri, hatırlatma CLI'ı, bakım işi) router'ın değil **servis katmanının** içinde ve
bazıları HTTP isteği dışında (CLI, arka plan bakım işi) çalışıyor. `BackgroundTasks` yalnızca istek
bağlamında vardır; her servise parametre olarak taşınması tüm imzaları değiştirir ve CLI'da hiç çalışmaz.

## Karar
- Tek giriş noktası `notify(db, user_id, type, ...)` uygulama içi bildirimi aynı işleme ekler ve
  e-postayı `session.info["pending_emails"]` kuyruğuna koyar.
- SQLAlchemy `after_commit` kancası kuyruğu küçük bir thread havuzuna (`mailer.send_async`) verir;
  `after_rollback` kuyruğu atar. Böylece **işlem geri alınırsa e-posta gitmez**, commit olursa yanıtı
  bekletmeden gider.
- `EMAIL_BACKEND=console|smtp|memory` (testlerde `memory`).

## Sonuçlar
- (+) Davranış ADR-007'nin hedefiyle aynı: yanıt gecikmez, gönderim hatası işlemi bozmaz.
- (+) HTTP isteği, CLI ve arka plan işi aynı yolu kullanır; rollback'te sahte e-posta gitmez.
- (−) Gönderim süreç içindedir; süreç commit'ten hemen sonra ölürse kuyruktaki e-posta kaybolabilir.
  Uygulama içi bildirim veritabanında kalıcı olduğu için kullanıcı bildirimi yine görür. Kalıcı kuyruk
  gerekirse (ör. yüksek hacim) bir iş kuyruğuna geçilir; bu ayrı bir ADR konusudur.
