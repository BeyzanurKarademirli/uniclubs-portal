# Teknik teslim ve demo akışı (WP14)

Son güncelleme: 5 Aralık 2026, main `b54df82` (#59 sonrası, prova kaydı eklendi). Kaynak: proje dokümanı §8 (UC-01–05), §16, §17, §19 (teslim) ve §25 (performans).

Bu dosya Codex'in yerel WP14 teslim notlarından (`WP14-TEKNIK-TESLIM.md`, `WP14-DEMO.md`) depoya taşındı ve güncel main ile karşılaştırılarak düzeltildi. Codex'in yerel kanıtları (prova çıktıları, Windows kurulum kaydı, geri yükleme sonucu) depoda yok. "Codex kanıtı" diye işaretli satırlar yeniden doğrulanmadı.

## Teknik özet

- React/TypeScript PWA, modüler FastAPI uygulamasına OpenAPI sözleşmesiyle bağlanır (`backend/openapi.json`, `frontend/src/api/schema.d.ts`).
- Backend katmanları: router (HTTP ve rol denetimi), servis (iş kuralları), repository (veri erişimi).
- Geliştirme SQLite ile, demo ve yük PostgreSQL 16 ile. Migration'lar `0007`'ye kadar (M13.2 şikâyet tablosu).
- Çerez oturumu + CSRF; mesaj görünürlüğü gönderen ve ilgili kulübün yöneticisiyle sınırlı ([ADR-013](adr/ADR-013-mesaj-gizliligi-ve-moderasyon.md)).
- Sohbet asistanı anahtar yokken 503 döner, çekirdek akışları etkilemez ([ADR-014](adr/ADR-014-herkese-acik-yapay-zeka-guvenligi.md)).
- Bakım döngüsü saatlik hatırlatma ve günlük saklama temizliği çalıştırır (`backend/app/periodic.py`, [ADR-015](adr/ADR-015-bildirim-saklama-politikasi.md), [KVKK envanteri](kvkk-veri-envanteri.md)).
- Kurulum: [README](../README.md); ön yüz uç rehberi: [on-yuz-entegrasyon-rehberi.md](on-yuz-entegrasyon-rehberi.md).

## Yayın kapıları

| Kapı | Durum | Kapatmak için gereken |
|---|---|---|
| CI (backend, backend-postgres, frontend, security) ve OpenAPI drift | Main `215fe5b` üzerinde dördü de yeşil. | Yayına aday SHA'da yeniden yeşil. |
| Yetki, CSRF, mesaj gizliliği (§13 T1–T3) | Backend testlerinde (auth, admin, messages, chat). | Nihai ekranlarla kabul. |
| Gizli bilgi ve depo hijyeni (T4/T7) | security işinde gitleaks yeşil; `.env`, veritabanı ve `backend/media/` gitignore'da. | Demo ortamının gizli değerleri yalnızca barındırma panelinde. |
| Üretim ayarları (T5/T6) | `ENV=production`'da `/docs` ve `/openapi.json` kapalı (`app/main.py`). Codex kanıtı: yerel HTTPS provasında CORS, güvenli çerez, CSRF ve PWA doğrulandı. | Gerçek demo ortamında TLS, köken ve çerez kontrolü. Canlı Groq ayrı karar (ADR-014). |
| Bağımlılıklar (T8) | `pip-audit` ve `npm audit` CI'da yeşil. | Bağımlılık değişirse yeniden. |
| Migration, yedek, medya | CI'da PostgreSQL migration geçişi yeşil. Codex kanıtı: izole PostgreSQL geri yüklemesinde tablolar, medya, PDF ve görsel aynı çıktı. | Demo ortamı için yedek ve geri yükleme sorumlusu. Render Free'de kalıcı disk yok: yüklenen görseller yeniden başlatmada silinir. |
| Yük (§25: 100 kullanıcı, p95 < 3 sn, hata < %1) | `backend/tools/load_test.py` ile 4 Aralık'ta PostgreSQL 16'da: en yavaş senaryo kayıt, p95 1,0 sn, tüm senaryolarda hata %0 (README, "Yük testi" bölümü). SQLite bu yükü kaldırmadı. | Demo barındırmasında (uyku sonrası açılış dahil) **doğrulanmadı**. |
| Bakım ve hatırlatma | `tests/test_periodic.py`; gerçek Uvicorn açılışında 100 günlük bildirimin silindiği görüldü (#46). | Demo ortamında tek worker ile döngünün çalıştığını gözle. |
| UC-01–05, cihaz, erişilebilirlik | 5 Aralık 2026, main `b54df82` (Beyza'nın #57–#59 ekranlarıyla): UC-01–05 ve M13 mesaj akışı nihai ekrandan, temiz seed ile 1280 px ve 360 px'te ikişer kez uçtan uca geçti (aşağıda "Prova kaydı"). | Fiziksel Android/iOS, Google Takvim içe aktarımı, sunumu yapacak bilgisayarda bir el provası. |
| Ekip ve teslim | Main güncel; Beyza'nın analitik, mesaj, rozet, `.ics` ve KVKK ekranları #57–#59 ile geldi. Sohbet penceresi (M15, #60) ve admin şikâyet incelemesi (M13.2, #65) de main'de: backend'in tüm uçlarının ekranı var. | Son sunum, iki prova ve teslim. Demo yerel yapılır (aşağıda); internet ortamı yalnız istenirse. |

## Bilinen sınırlar ve sıra

- **M13.2 mesaj moderasyonu** ([ADR-013](adr/ADR-013-mesaj-gizliligi-ve-moderasyon.md), Accepted 5 Aralık 2026): backend #49 ile main'de (şikâyet, admin incelemesi, gizleme). Öğrencinin ve yöneticinin "Report" düğmesi #58 ile ekranda; admin inceleme ekranı #65 ile `/system-admin/reports` altında (aşağıda "Prova kaydı", 5 Aralık akşamı). Gizlenen mesaj ekranda "Bu mesaj gizlendi" olarak görünür (`is_hidden`).
- **Aydınlatma metni:** ders projesi; veri sorumlusu proje ekibi ([kvkk-veri-envanteri.md](kvkk-veri-envanteri.md)).

## Demo akışı (UC-01–05)

Demoda sentetik hesaplar (`python -m cli.seed`, parola `Demo1234!`), tek koltuklu onaylı bir etkinlik ve boş bir test takvimi kullanılır. Her prova ayrı veriyle başlar; kaynak SHA, ortam, cihaz ve sonuç kaydedilir.

| Adım | Gösterilecek iş | Sınır |
|---|---|---|
| UC-01 | Afiş QR'ını aç, girişten sonra kayıt sayfasına dön, kaydı tamamla, takvim bağlantısını göster. | `.ics` indirme ve Google Takvim bağlantısı etkinlik detayında. Gerçek takvime aktarım fiziksel testte. |
| UC-02 | İkinci öğrenci dolu etkinliğin bekleme listesine girer. İlk öğrenci iptal edince terfi bildirimini ve yeni kaydı göster. | Uygulama içi bildirim; e-posta teslimi ayrı (SMTP demo ortamında tanımlı değilse gösterilmez). |
| UC-03 | Kulüp yöneticisi yoklamayı açar, öğrenci QR ile katılır, yönetici kapatır, öğrenci PDF sertifikayı açar. | Kayıt etkinlik **başlayınca kapanır**, yoklama başlangıçta açılır. Öğrenci etkinlik başlamadan kaydolmalı (kontrol listesi 5. adım). |
| UC-04 | Katılan öğrenci bitmiş etkinliğe puan ve yorum verir; ortalamayı etkinlik ve ana sayfada göster. | Seed'de puan vermemiş katılımcı `ogrenci4` (ortalama 4,7 → 4,5 olur). |
| UC-05 | Kulüp yöneticisi analitik filtresini değiştirir, üye/yoklama raporunu CSV ve XLSX indirir. | Kulüp paneli > Analytics. |
| M13 | Öğrenci kulübe yazar, yönetici gelen kutusundan yanıtlar, öğrenci yanıtı görür (gerekirse "Report"). | Şikâyetin admin ekranı yok; uç hazır (ADR-013). |

## Yerel demo kontrol listesi

Karar önerisi (4 Aralık 2026): sunum tek bilgisayardan, yerel kurulumla yapılır. İnternet, hesap veya barındırma gerekmez; demo parolaları dışarı açılmaz. İnternet adresi istenirse Render/Neon kurulumu sonradan eklenir.

**Bir gün önce**

1. `main`'i çek; GitHub'da main'in dört CI işinin yeşil olduğunu ve teslim SHA'sını not et.
2. Temiz veritabanı: backend sunucusunu kapat, `backend\uniclubs.db` ve `backend\media\` klasörünü sil (yalnız demo verisi içerir), sonra `backend` klasöründe `alembic upgrade head` ve `python -m cli.seed`. Seed tarihleri yüklendiği güne göre kurulur: bu adımı demo gününe en yakın zamanda yap.
3. Backend: `calistir_windows.bat` (veya `uvicorn app.main:app`), ön yüz: `frontend` klasöründe `npm ci` ve `npm run dev`. Sağlık: `http://localhost:8000/healthz` 200, `http://localhost:5173` açılıyor.
4. Hesapları dene: `admin@demo.edu`, `yonetici@demo.edu`, `ogrenci1@demo.edu`, `ogrenci3@demo.edu` (parola `Demo1234!`). Üç ayrı tarayıcı profili (veya bir normal + bir gizli pencere) aç: öğrenci, ikinci öğrenci, kulüp yöneticisi.
5. UC-03 için yönetici panelinden demo saatinde başlayan, 1 saatlik bir etkinlik oluştur ve admin olarak onayla (yoklama etkinlik başında açılır). Öğrenci bu etkinliğe **başlamadan önce** kayıt olmalı: başlamış etkinliğe kayıt `409 event_started` ("Etkinlik başladı; bu işlem kapalı") döner ve bu tasarım gereğidir. Sıra: kayıt → başlangıç saati → yoklamayı aç → QR ile katılım → kapat → PDF. Etkinliği demo anından birkaç dakika sonrası için açmak yeterli.
6. Sohbet: `GROQ_API_KEY` yalnız yerel `backend\.env` içinde (depoya ve sohbete asla girmez). Anahtar yoksa ekran "şu anda kullanılamıyor" gösterir; provada hangisinin geçerli olduğunu kaydet.
7. Bir tam prova (UC-01…05); süre, sonuç ve takılan yer `uniclubs-worklog\PROGRESS.md`'ye.

**Demo günü**

- Bilgisayar şarjda, uyku modu kapalı, bildirimler sessiz; tarayıcı yakınlaştırması %100–125.
- İnternet gerekmez; Google Takvim bağlantısı internet ister, yoksa yalnız `.ics` indirmesi gösterilir.
- Sunucu pencereleri açık kalır. `ERR_CONNECTION_REFUSED` görülürse ilgili pencere kapanmıştır: README "Sorun giderme".

**Yedekler**

- Aynı kurulum ikinci bir bilgisayarda (Beyza'nınki) hazır ve bir kez denenmiş.
- UC-01…05'in 2–3 dakikalık ekran kaydı (son prova sırasında alınır).
- Yük ve güvenlik kanıtı için README "Yük testi" sonuçları ve CI ekran görüntüsü sunuma eklenir; SQLite yerel demo tek kullanıcı içindir, yük iddiası PostgreSQL ölçümüne dayanır.

## Prova kaydı

**5 Aralık 2026, main `b54df82`, Windows 11, SQLite (temiz seed), Vite geliştirme sunucusu, Chromium (Playwright).** Her genişlik ayrı, temiz veritabanıyla; her kullanıcı ayrı tarayıcı oturumunda.

| Adım | 1280 px | 360 px |
|---|---|---|
| UC-01 QR bağlantısı → giriş → kayıt sayfasına dönüş → kayıt → `.ics` indirme, Google Takvim bağlantısı | Geçti | Geçti |
| UC-02 dolu etkinlikte bekleme listesi (#1) → kayıtlı öğrenci iptal → terfi bildirimi → kayıtlı görünüm | Geçti | Geçti |
| UC-03 etkinlik oluştur → admin onayı → kayıt → yoklama aç (QR) → QR bağlantısıyla katılım → kapat (1 sertifika) → panelde PDF | Geçti | Geçti |
| UC-04 puan + yorum → etkinlikte "4,5 / 4 kişi" → ana sayfada | Geçti | Geçti |
| UC-05 analitik → tarih filtresi ekranı günceller → üye CSV (UTF-8 BOM, e-posta yok) ve yoklama XLSX | Geçti | Geçti |
| M13 mesaj → yanıt → öğrencide yanıt → şikâyet | Geçti | Geçti |
| Profil rozetleri, kayıt ekranından KVKK metni, sertifika doğrulama | Geçti | Geçti |

Süre (UC-03'teki etkinlik başlangıcını bekleme dahil): 1280 px 195 sn, 360 px 154 sn. Hiçbir adımda 5xx, sayfa istisnası veya yatay kaydırma görülmedi.

Bulgular ve sonuçları:

- Seed verisindeki öğrencilerin profilinde rozet yoktu (rozetler yoklama kapanışında ve puanlamada verilir, seed bu adımları atlıyordu). Seed artık aynı kurallarla rozet veriyor.
- Üst menüdeki ad büyük harfle "ÖĞRENCI" görünüyordu (CSS `uppercase`, `lang="en"`). Ad bağlantısı `lang="tr"` aldı: "ÖĞRENCİ".
- Yoklama ekranı açılışta jetonu ister. Yoklama kapalıyken bu 409 döner ve konsolda görünür. Ekran doğru çalışıyor; yalnız konsol kaydı.
- Prova aracındaki Chromium, PDF indirmelerini (uygulamadan bağımsız bir kontrol PDF'iyle de) iptal ediyor. Sertifika adresi aynı oturumla istendi: 200, `application/pdf`, `attachment`, `%PDF`. **Gerçek tarayıcıda "Download PDF" düğmesi sunum bilgisayarında bir kez elle denenmeli.**

**5 Aralık 2026 akşamı, main `c8ad63b` (#60 sohbet penceresi, #65 şikâyet ekranı) + #64 backend, aynı ortam, prova veritabanı.**

| Adım | 1280 px | 360 px |
|---|---|---|
| M13.2 öğrenci kulüp yanıtını "Report" ile şikâyet eder → admin listesinde içerik görünmez → "Open message" içeriği açar → "Hide message" (onaylı) → "Hidden" sekmesi → öğrencide "This message was hidden.", metin yok → denetim kaydında `message.report`, `message_report.review`, `message_report.hide` | Geçti | Geçti |
| M13.2 ikinci şikâyet → "Dismiss report" → "Dismissed" sekmesi | Geçti | Hız sınırına takıldı (aşağıda) |
| M15 sohbet penceresi, gerçek Groq anahtarı (`openai/gpt-oss-20b`): ziyaretçi yaklaşan etkinlikleri sorar → yalnız gelecek etkinlikler, tarih sırasıyla, Türkçe; üyelik adımları ekrandaki düğme adlarıyla; giriş yapmış öğrencinin "kayıtlı olduğum etkinlikler" sorusu → "Üzgünüm, bu konuda bilgim yok." | Geçti | Geçti |

- Sohbet cevapları yaklaşık 1 sn sürdü. Kişisel veri sızma ve talimat enjeksiyonu denemeleri reddedildi; yabancı Origin 403 aldı. İlk denemede geçmiş etkinlik "yaklaşan" sayıldı ve Markdown yıldızları pencerede ham göründü; ikisi de #64 ile düzeltildi.
- Aynı dakikada art arda çalıştırılan prova betikleri mesaj ve şikâyet uçlarında 429 `rate_limit_exceeded` aldı. Bu M25 hız sınırının beklenen davranışıdır; reddetme adımı 1280 px'te geçti. Canlı demoda aynı hesapla dakikada çok sayıda mesaj gönderilmemeli.
- Sohbet demoda canlı gösterilir (ADR-014 Accepted, 5 Aralık 2026). Anahtar yalnız sunum bilgisayarındaki `backend\.env` içinde.

## Sunum sırası

1. Öğrenci ve kulüp yöneticisinin ihtiyacı; QR kaydı ve dolu etkinlikte otomatik terfi.
2. Aynı etkinlik üzerinden yoklama, sertifika ve puan.
3. Analitik ve dışa aktarma ekranları hazırsa rapor akışıyla kapanış.
4. Mimari savunma: modüler monolit, rol ve nesne kapsamı, OpenAPI sözleşmesi, yük ölçümü.

Takvim, SMTP veya Groq kapalıysa provada hangi dış işlevin çalışmadığını kaydedin ve ekrandaki kabul durumunu açık tutun.
