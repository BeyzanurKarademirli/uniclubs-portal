# ADR-015: Bildirim saklama politikası

- **Durum:** Kabul edildi (Accepted), 4 Aralık 2026, Meryem: uygulanan davranış NFR-15'e uygun (#46)
- **Tarih:** 2026-12-01
- **İlgili:** M20, FR-38–FR-40 (PDF §6, s. 12), NFR-15/17 (§7, s. 14),
  §11.5 (s. 23), §13 KVKK veri envanteri (s. 30), TC-19/20 (§15, s. 34),
  §16 (s. 37), ADR-008 (§23, s. 51) ve [ADR-011](ADR-011-eposta-commit-sonrasi.md).

## Bağlam ve çelişki

NFR-15 ve KVKK envanteri bildirimler için 90 gün, mesajlar ve audit log için bir yıl öngörüyor.
Çelişki giderildi (4 Aralık 2026): önceden §11.5 ve [temizlik komutu](../../backend/cli/prune_notifications.py)
90 günden eski bildirimlerde yalnızca `is_read=True` kayıtlarını temizliyor, okunmamış kayıtları
süre sınırına tabi tutmuyordu; artık okunma durumundan bağımsız `created_at` esas alınır. `--all` ayrıca mesajları `sent_at`, audit log kayıtlarını
`created_at` üzerinden mevcut 365 günlük eşikle temizliyor.

## Alternatifler

- Mevcut okunmuş kayıt filtresini korumak, okunmamış geçmişi saklar ve 90 günlük üst sınırı karşılamaz.
- Okunma anını başlangıç almak, sonradan okunan kayıtların süresini uzatır ve okunmayanları belirsiz bırakır.
- Oluşturulma zamanını esas almak, tüm bildirimler için tek bir süre ve test edilebilir eşik sağlar.

## Öneri

Uygulama içi bildirimler, okunma durumundan bağımsız olarak UTC `created_at` değerinden
itibaren 90 gün saklanır. Okundu işaretleme `created_at` değerini ve saklama süresini korur.
Tam 90 güne ulaşan kayıtlar ilk başarılı planlı temizlikte kaldırılır. [Mevcut CLI](../../backend/cli/prune_notifications.py)
yeniden kullanılır ve günlük çalışacak şekilde planlanır. Kabul edilirse §11.5'in yalnız
okunmuş kayıtları temizleyen davranışı değişir. Mesaj ve audit log için mevcut bir yıllık
politika korunur. Sertifika ve rozet saklama süreleri bu ADR'nin kapsamı dışındadır.

## Sonuçlar

- (+) Okunmamış bildirimler de süre sonunda temizlenir ve biriken kişisel veri azalır.
- (−) Kullanıcı 90 gün içinde açmadığı bildirimi daha sonra listede göremez.
- (−) Başarısız zamanlayıcı çalışmaları temizliği geciktirebilir. İşin başarısı ve gecikmesi izlenir.

## Güvenlik ve veri gizliliği

Bildirimler yalnızca sahibine görünür. Temizlik bildirim satırıyla sınırlı kalır. İlgili mesaj,
sertifika, etkinlik, başvuru, rozet ve bildirim tercihleri korunur. Operasyon günlüğünde silinen
kayıt sayısı ve çalışma sonucu tutulabilir. Kişi tanımlayıcıları, başlık ve içerik günlük dışında
kalır. Audit log'un salt ekleme koruması ve mevcut süre istisnası korunur. Üretim öncesinde politika
kurumun veri sorumlusuyla gözden geçirilir.

## Sonraki implementasyon gereksinimleri ve açık kararlar

- UTC zaman hesabı korunur. `--dry-run` desteği, zamanlayıcı sahipliği ve hata bildirimi ekipçe değerlendirilir.
- [Hatırlatma komutu](../../backend/cli/send_reminders.py), bildirimdeki `dedupe_key` ile tekrar
  üretimi engeller. [Bildirim modelindeki](../../backend/app/modules/notifications/models.py)
  `(user_id, dedupe_key)` tekilliği ilgili satır silinince ortadan kalkar. Uzun süre ertelenen
  etkinlikler ve yeniden çalıştırmalar için FR-40 tekrarsızlığının hangi süre ve yöntemle
  korunacağı tasarım onayından önce belirlenir.
- **Karar (4 Aralık 2026):** tekrar üretim sorunu kapanır. Hatırlatma yalnızca etkinlik
  başlangıcından 23–25 saat önceki pencerede üretildiği için ([send_reminders](../../backend/cli/send_reminders.py)),
  bildirim satırı 90 gün sonra silinse bile aynı etkinlik için yeniden üretilmez.
- `(user_id, dedupe_key)` tekilliği, satır 90 günde silinince biter; bu yüzden saklama süresinden eski bir
  etkinlik için hatırlatma zaten üretilmez (pencere 23–25 saat). Ertelenen bir etkinliğin ikinci hatırlatması
  ise anahtar etkinlik başlangıcını içerdiğinde (`reminder:{etkinlik}:{başlangıç}:{kullanıcı}`) üretilir;
  anahtar bu biçime geçene kadar erteleme sonrası hatırlatma bastırılır (açık madde, #46 takibi).
- Uygulama (#46): bildirim 90 gün, mesaj ve audit log 1 yıl; uygulama içi bakım döngüsü günde bir
  temizler, saatte bir hatırlatma üretir (`backend/app/periodic.py`). Başarısız temizlik 24 saat
  değil 1 saat sonra yeniden denenir.

## Doğrulama ve kabul kriterleri

- Sabit UTC saatiyle 90 günden eski ve tam eşikteki okunmuş/okunmamış kayıtlar silinir, daha genç
  kayıtlar korunur. Okundu işaretlemek süreyi değiştirmez.
- Günlük komut aynı zaman ve veriyle tekrarlandığında ikinci çalıştırma ek silme yapmaz.
  İlişkili kayıtlar korunur. `--all` ve audit log süre istisnası mevcut kuralları izler.
- TC-19/20 yeniden çalıştırılır. Eski hatırlatma satırı temizlendikten sonraki tekrar üretim
  davranışı ayrıca doğrulanır.
- [Mevcut bildirim testi](../../backend/tests/test_notifications.py)
  `test_prune_old_read_notifications_only` bugünkü davranışı belgeler.
  [Audit süre testi](../../backend/tests/test_doc_compliance.py)
  `test_audit_retention_prune_still_allowed` korunacak istisnayı kapsar.
