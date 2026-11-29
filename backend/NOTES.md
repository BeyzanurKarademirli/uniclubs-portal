# Backend notları (Meryem'in kısmı)

Bu dosya dokümandaki (UniClubs Portal Proje Dokümantasyonu v1.1) tasarımdan **sapmaları**, ekip arkadaşlarına
**devir noktalarını** ve **bilinen sınırları** listeler.

## Tamamlanan modüller
M01–M12 (M13 hariç), M14, M16, M17, M20, M24, M27, M28 + M25'in brute-force/audit kısmı (audit log görüntüleme dahil).
Dilara'da kalan: M13 mesajlaşma, M15 sohbet, M18 takvim/.ics, M19 galeri butonu (alan hazır), M21 analitik,
M22 rozet, M23 dışa aktarma, M25 hız sınırı (slowapi).

## Dokümandan sapmalar / ek kararlar
- **ADR-007**: e-posta `BackgroundTasks` yerine SQLAlchemy `after_commit` kancası + küçük thread havuzu ile gönderilir.
  Sebep: `notify()` her serviste çağrılıyor; `BackgroundTasks` taşımak tüm imzaları değiştirirdi. Davranış aynı:
  commit sonrası, hata işlemi bozmaz (`app/core/mailer.py`, `notifications/service.py`).
- **Kontenjan kilidi**: `UPDATE events SET id=id` ile işlemin ilk ifadesinde yazma kilidi (SQLite: yazıcı kilidi,
  PostgreSQL: satır kilidi). Aynı teknik proje ekibi kabul sayısında da var.
- **Yoklama penceresi (Q3)**: etkinlik başladıktan sonra açılır, bitişten en geç 60 dk sonra kapanır.
- **Yoklama kaldırılırsa sertifika silinir**, kapalı yoklamada manuel işaretlenirse üretilir.
- Kulüp yöneticisi hesabı açılınca otomatik **Student** profili oluşur (yetki matrisi: yönetici öğrenci yeteneklerine sahip).
- `login_attempts` tablosu (21. tablo) brute-force koruması için eklendi.
- Etkinlik reddi: `POST /events/{id}/reject` etkinliği siler, yöneticiye bildirim gönderir, audit log yazar.
- Görseller (`/clubs/{id}/logo`, `/events/{id}/image`, `/announcements/{id}/image`) ayrı `multipart` uç noktalarıdır.
  Yalnızca `/media/images` sunulur; sertifika PDF'leri dışarı açılmaz.
- `GET /stats/home` 5 dk önbellekli (`STATS_CACHE_SECONDS`, 0 = kapalı).

## Devir noktaları
- **Dilara / M13**: yanıt bildirimi için `notify(db, user_id, "message_reply", ...)` hazır tip. Mesaj saklama (1 yıl)
  `python -m cli.prune_notifications --all` içinde.
- **Dilara / M22 rozet**: yoklama kapanışı (`attendance.service.close_attendance` / `manual_mark`), puanlama
  (`ratings.service.rate`) ve ekip kabulü (`teams.service.decide`) sonrası çağrılacak yerler.
- **Beyza**: `openapi.json` güncel (yeniden üretmek için `python -c "import json;from app.main import app;json.dump(app.openapi(),open('openapi.json','w'),ensure_ascii=False,indent=1)"`).
  Hata yanıtı her yerde `{code, message, details}`. CSRF: giriş sonrası `csrf_token` çerezini `X-CSRF-Token` başlığına yazın.
  `/events/:id/check-in?t=<token>` sayfası onay ekranı gösterip `POST /events/{id}/check-in` {token} atmalı.

## Çalıştırma
```
python -m cli.seed                    # demo verisi (boş DB'ye; parola Demo1234!: admin@demo.edu, yonetici@demo.edu, ogrenci1..5@demo.edu)
python -m cli.create_admin admin@firat.edu.tr "Parola123!"
python -m cli.send_reminders          # saatlik
python -m cli.prune_notifications     # günlük (--all: mesaj + audit 1 yıl)
```

## Bilinen sınırlar
- **Swagger**: `/docs` → Authorize (kullanıcı adı = e-posta). `POST /auth/token` yalnızca geliştirmede açıktır, ENV=production'da 404. Bearer başlığı CSRF'ye tabi değildir; tarayıcı uygulaması çerez + `X-CSRF-Token` kullanır (ADR-009).
- **N+1**: `GET /teams` her ilan için birkaç sorgu çalıştırır (NFR-06 "sabit sorgu sayısı" bu uç noktada sağlanmıyor); sayfa boyutu 20 iken sorun değil, ölçekte toplulaştırmaya çevrilmeli.
- Proje genelinde sorgu sayacı testi (NFR-06) yazılmadı.
- SQLite tek yazıcı; yoğun yazmada PostgreSQL'e geçiş (DATABASE_URL). Eşzamanlılık testleri SQLite'ta çalışır;
  CI'da PostgreSQL ile de koşulmalı (dokümandaki adım 3 henüz yok).
- Yük testi (Locust) ve ölçülmüş performans değerleri yapılmadı (doküman bölüm 25'te "ölçülecek").
- Hesap silme: kişisel veri anonimleşir; yönetici/admin hesapları bu uç noktadan silinemez.
- PDF sertifika örnek çıktıyla gözle kontrol edildi (Türkçe karakterler ve QR doğru); farklı uzunlukta ad/etkinlik başlıklarıyla taşma denenmedi.
