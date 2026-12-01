# ADR-014: Herkese açık yapay zekâ asistanının güvenliği

- **Durum:** Öneri (Proposed). Ekip onayı ve teknik tasarım doğrulaması bekleniyor.
- **Tarih:** 2026-12-01
- **Temel gereksinim:** FR-30, M15 asistanı (§6, s. 11).
- **Önerilen genişletilmiş kapsam:** FR-35, herkese açık toplantı özetleri (§6, s. 12).
- **İlgili:** M15, M25, NFR-04/05/13/16 (s. 13–14), TC-25 (§15, s. 35), §11.8 (s. 24), §11.12 (s. 25), §12 (s. 25, 27), §13 T6 ve TM7/TM8/TM11 (s. 28–29), §14 (s. 32).
- **Kaynaklar:** UniClubs Portal Proje Dokümantasyonu, [kimlik ve CSRF](../../backend/app/core/deps.py), [oturum router’ı](../../backend/app/modules/auth/router.py), [API istemcisi](../../frontend/src/api/client.ts), [ortam ayarları](../../backend/app/core/config.py).

## Bağlam

§11.12, Groq tabanlı asistanın aktif kulüp ve onaylı etkinlik bilgisiyle yanıt vermesini tarif eder. §12, `POST /chat` erişimini herkese açar ve CSRF jetonunu giriş akışında tanımlar. §13’teki T6 sohbet için CSRF’yi zorunlu kılar. Mevcut çerez akışında `current_user`, girişte verilen jetonu oturumlu yazma isteklerinde doğrular. `optional_user`, kimlik veya CSRF hatasını anonim sonuç olarak döndürebilir. Ziyaretçi sohbeti için jeton edinme ve doğrulama akışı ayrıca tasarlanmalıdır.

## Değerlendirilen alternatifler

- Asistanı oturumlu kullanıcılara açmak mevcut CSRF akışını kullanır, ziyaretçi erişimini kısıtlar.
- Anonim istekleri yalnızca köken ve hız kontrolleriyle kabul etmek uygulamayı basitleştirir, T6’daki CSRF şartını karşılamaz.
- Herkese açık erişimde sohbet için anonim CSRF doğrulaması tanımlamak ürün hedefini ve T6 şartını karşılar. Mevcut çerez ve istemci davranışıyla uyumluluk testi gerektirir.

## Karar önerisi

1. Asistan ziyaretçilere ve oturumlu kullanıcılara açık olur. Her iki tarayıcı akışında CSRF doğrulanır. Geçersiz oturum veya CSRF sonucu, anonim istek olarak kabul edilmeden ele alınır.
2. Backend, bütün roller için aynı kamuya açık alan listesini uygular. Aktif ve onaylı kulüpler ile görünür, onaylı etkinlikler temel kapsamdır. Yayımlanmış ve herkese açık duyurular ile uygun, herkese açık toplantı özetleri önerilen genişlemedir. Kulübe bağlı içerik için kulübün kamuya açık olması da aranır.
3. Özel mesajlar, öğrenci kişisel verileri, üye listeleri, audit kayıtları ve sistem sırları sunucunun seçtiği model bağlamının dışında tutulur. Alan ve nesne erişimi backend’de uygulanır. Model arayüzü metin üretimiyle sınırlıdır. Veritabanı yazma, araç çağırma ve yönetim yetkileri bu arayüzün dışındadır.
4. Girdi 1–500 karakterdir. Ziyaretçi için güvenilen ağ katmanından belirlenen IP, oturumlu kullanıcı için doğrulanmış kullanıcı kimliği başına dakikada 10 istek uygulanır. Aşım `429` döndürür. Servis kotası ve toplu kötüye kullanım sınırları ayrıca değerlendirilir.

## Güvenlik, gizlilik ve sonuçlar

- (+) Sunucu tarafı alan listesi, istem enjeksiyonunun modelin erişebildiği veriyi genişletmesini önler. Sistem talimatları, kullanıcı girdisi ve kaynak metninden ayrı işlenir. Yanıt güvenli metin olarak gösterilir, ham HTML işlenmez.
- (+) `GROQ_API_KEY` yalnızca backend ortam değişkeninden alınır. Eksik anahtar veya dış servis hatası kullanıcıya anlaşılır biçimde gösterilir, iç ayrıntılar dışarı verilmez. Zaman aşımı ve hata yalıtımı kayıt, yoklama ve sertifika akışlarını korur.
- (−) Anonim ziyaretçi koruması, ortak IP’ler ve birden fazla sunucu örneği için ek yük getirir. Uygulama sohbet geçmişini veritabanına kalıcı yazmaz. Kullanıcı mesajı kişisel veri içerebilir ve dış hizmetin veri tutma koşulları ayrıca geçerlidir. Üretimden önce veri minimizasyonu, günlükler, sağlayıcı saklama ve aktarım koşulları değerlendirilir.

## Sonraki implementasyon ve açık kararlar

Anonim jetonun edinme, geçerlilik ve doğrulama akışı ile oturumlu çerez akışı birlikte doğrulanmalıdır. Güvenilen proxy/IP kaynağı, limit penceresi, dağıtık sayaç, toplam kota, kamuya açık duyuru ve toplantı alanları, kullanıcı girdisi filtreleme ve dış hizmet koşulları ekip kararına açıktır. [Etkinlik](../../backend/app/modules/events/repository.py), [duyuru](../../backend/app/modules/announcements/repository.py) ve [toplantı](../../backend/app/modules/meetings/service.py) görünürlük kuralları başlangıç noktasıdır.

## Doğrulama ve kabul kriterleri

- Geçerli ziyaretçi ve oturumlu istek başarılı olur. Eksik veya geçersiz CSRF ve beklenmeyen köken reddedilir. Boş ve 501 karakterli girdi sağlayıcı çağrısından önce reddedilir.
- TC-25 her iki kimlik türü için doğrulanır. Dakikadaki 11. istek `429` döndürür ve sağlayıcıya iletilmez.
- Sahte sağlayıcıyla özel ve yayımlanmamış verilerin, sırların ve istem enjeksiyonu altında yetki dışı alanların bağlama girmediği doğrulanır. Yanıt güvenli metin olarak görünür.
- Eksik anahtar, kota ve zaman aşımı hatalarında çekirdek akışlar başarılı kalır. İstek/yanıt içeriğinin veritabanına veya uygulama günlüklerine kalıcı yazılmadığı doğrulanır.
