# ADR-012: Zamana bağlı durumlar okuma anında hesaplanır, bakım işi kalıcılaştırır

- **Durum:** Kabul edildi (2026-11-30)
- **İlgili:** Doküman §4 ("GET ile durum değişmez"), §11.2 (yoklama), §11.3/4 (bekleme listesi kapanışı),
  FR-21, NFR-06; `app/jobs.py`, `app/modules/events/repository.py`

## Bağlam
Etkinlik durumu (`upcoming/ongoing/past`) saatle değişir. İlk sürümde `GET /events` her çağrıda
durumları yeniden hesaplayıp veritabanına yazıyordu; bu §4'e aykırıydı ve detay uç noktasında durum
eskiyebiliyordu. Ayrıca yoklama penceresi kendiliğinden dolduğunda (yönetici "kapat"a basmazsa)
sertifika hiç üretilmiyordu.

## Karar
1. `events.starts_at` ve `events.ends_at` sütunları `event_date/event_time/duration_minutes`'tan
   ORM kancasıyla türetilir (migration 0003 mevcut kayıtları doldurur). Durum filtreleri bu
   sütunlarla SQL'de hesaplanır; API yanıtındaki `status` her okumada saatten hesaplanır.
   **Hiçbir GET isteği yazmaz** (testle güvence: `test_get_requests_do_not_write`).
2. Zamanla gereken yazmalar tek bir idempotent bakım işinde toplanır (`app/jobs.run_maintenance`):
   saklanan `status` sütununu günceller, başlamış etkinliklerin bekleme listesini kapatır,
   penceresi dolmuş yoklamaların sertifikalarını üretir (audit: `attendance.auto_close`).
3. İş uygulama içinde `MAINTENANCE_INTERVAL_SECONDS` (varsayılan 60 sn) aralıkla çalışır; istenirse
   kapatılıp cron ile `python -m cli.maintenance` olarak çalıştırılır.

## Sonuçlar
- (+) §4'e uyum; durum her yanıtta doğru; sertifika yöneticinin unutmasına bağlı değil.
- (+) Birden çok işçi (worker) aynı işi çalıştırsa da idempotent olduğu için sonuç değişmez.
- (−) Saklanan `status` sütunu en fazla bir bakım aralığı kadar geride kalabilir; API bunu kullanmaz,
  yalnızca rapor/dışa aktarma gibi doğrudan veritabanı okuyan yerler etkilenir.
