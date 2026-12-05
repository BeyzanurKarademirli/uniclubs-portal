# ADR-013: Mesaj gizliliği ve şikâyetle sınırlı moderasyon

- **Durum:** M13 temel gizlilik Accepted. M13.2 moderasyon Accepted (5 Aralık 2026).
- **Tarih:** 2026-12-01
- **İlgili:** PDF §4 (s. 5–6), FR-26–28 (s. 11), NFR-05 ve NFR-14/15 (s. 13–14), §11.4–11.5 (s. 22–23), §12 (s. 27), §13 T3, TM7, TM8 ve KVKK veri envanteri (s. 28–30), §15 TC-23/27/28 (s. 35), §19 (s. 43).

## Bağlam ve çelişki

PDF §4 sistem yöneticisinin gelen kutusu yetkisini “Tümü” olarak gösterir. §11.4 de görünürlüğe sistem yöneticisini ekler. FR-28, T3 ve KVKK veri envanteri erişimi gönderene ve ilgili kulüp yöneticisine sınırlar. §12 gelen kutusunun yetkisini kulüp yöneticisine bağlar. §4 ve §11.4, aşağıdaki erişim kararıyla uyumlu hale getirilmelidir.

[Mesaj modeli](../../backend/app/modules/messages/models.py) gönderen, alıcı kulüp, üst mesaj, kalıcı mesaj kökeni ve okundu durumunu temsil eder.

## Alternatifler

- Tüm gelen kutularını sistem yöneticisine açmak incelemeyi kolaylaştırır ve ilgisiz özel konuşmaları açığa çıkarır.
- Erişimi konuşma taraflarıyla sınırlamak gereksiz ifşayı önler ve inceleme için ayrı süreç gerektirir.
- Şikâyete bağlı sınırlı erişim belirli olayların incelenmesini sağlar. Vaka kapsamı ve saklama kuralları tasarlanmalıdır.

## Karar

**M13 temel gizlilik — Accepted.** Olağan erişim, konuşmayı gönderen olarak başlatan kullanıcı ve ilgili kulübün yetkili yöneticisiyle sınırlıdır. Gönderen, kendi konuşmasındaki yönetici yanıtlarını görebilir. Sistem yöneticisinin rolü genel mesaj erişimi vermez. Kendi konuşmasını gönderen sıfatıyla görebilir. Ziyaretçiler, ilgisiz öğrenciler ve başka kulüp yöneticileri özel konuşmalara erişemez. Backend liste, zincir, okunmamış sayaç, okundu ve yanıt işlemlerinde yetkiyi nesne düzeyinde denetler.

M13.1'de oturumlu kullanıcı konuşmayı başlatır ve yetkili kulüp yöneticisi ana mesaja yanıt verir. Öğrencinin zincir içi takibi sonraki sürüm kapsamındadır. Atama değiştiğinde eski yönetici gelen kutusunu kaybeder ve yeni yönetici mevcut gelen kutusunu devralır. Yeniden atamada aynı güncel yetki uygulanır. Eski yanıtın yazarı olmak erişim yetkisi vermez. Konuşmayı başlatanın erişimi sürer.

**M13.2 şikâyet ve moderasyon — Accepted (5 Aralık 2026).** Konuşmanın yetkili tarafları uygunsuz mesajı şikâyet edebilir. Sistem yöneticisinin incelemesi şikâyet edilen içerik ve vaka için gerekli konuşma bağlamıyla sınırlanır. Diğer konuşmaların gizliliği korunur. İnceleme ve moderasyon, işlem ve vaka referanslarıyla [audit log’a](../../backend/app/modules/audit/models.py) kaydedilir. Tam mesaj metni ve gereksiz kişisel veri kayda alınmaz. Kontrollü gizleme kalıcı silmeye alternatif olarak değerlendirilir. Sistem panelinde içerik göstermeyen toplu istatistikler bulunabilir.

İnceleme görünümünün GET istekleri [ADR-012](ADR-012-zamana-bagli-durum.md) uyarınca veritabanına yazmaz. İncelemeyi başlatmak ve moderasyon işlemlerini kaydetmek için audit kaydı üreten uygun yazma istekleri ileride tasarlanacaktır.

## İmplementasyon gereksinimleri

- Gönderen kimliği ve adı oturumdan alınır. İçerik 1–1000 karakterle, gönderim kullanıcı başına dakikada 5 mesajla sınırlanır. Ham HTML gösterilmez (TM7).
- Yönetici okundu işareti, okunmamış sayı ve zincirli yanıtı kullanabilir. [Bildirim servisi](../../backend/app/modules/notifications/service.py) `message_reply` tipini tanır. Yanıt bildirimi asgari veriyle oluşturulur (TM8). E-posta kullanıcı tercihine ve [ADR-011](ADR-011-eposta-commit-sonrasi.md) uyarınca commit’e bağlıdır.
- Çerezle yapılan yazma istekleri mevcut [CSRF denetimini](../../backend/app/core/deps.py) kullanır.
- Mesajlar bir yıl saklanır. [Bakım komutu](../../backend/cli/prune_notifications.py) `--all` ile gönderim tarihine göre 365 gün uygular. [Hesap kapatma](../../backend/app/modules/auth/repository.py) gönderen bağlantısını kaldırıp gösterilen adı anonimleştirir.
- Kalıcı `message_kind` kökü, yanıtı ve kökeni doğrulanamayan kaydı ayırır. Ana mesajın silinmesiyle üst bağlantısı boşalan kayıt yanıt olarak kalır ve listelerden, zincirlerden ve sayaçtan çıkar. Geçmişi kanıtlanamayan kayıtlar saklanır ve normal konuşma erişimine girmez.
- Bildirim bağlantısı `/messages?t=<ana_mesaj_id>` biçimindedir. PostgreSQL dizisi ve SQLite `AUTOINCREMENT` silinen mesaj kimliğinin yeni bir konuşmaya verilmesini önler. Geçiş, mevcut mesajlar ile saklanan bildirim bağlantılarının kimlik sınırını gözetir.

## Sonuçlar ve gizlilik etkisi

- (+) Olağan erişim FR-28 ile tutarlıdır. Nesne denetimi doğrudan kimlik erişiminde ve listelerde aynı kapsamı korur.
- (−) İstisnai müdahale için ayrı süreç gerekir. M13.2 kabul edilirse incelemeciye sınırlı özel içerik açılır. Veri minimizasyonu ve erişim izi ayrıca doğrulanmalıdır.

## Açık kararlar

- Şikâyet saklama süresi, mesajın bir yıllık süresiyle ilişkisi, gerekli bağlam, inceleme rolleri, gizleme/geri alma, bildirim ve itiraz.

## Uygulama durumu (4 Aralık 2026)

Backend ekip kararıyla (önce mesaj ekranı, zaman kalırsa moderasyon) uygulandı. **5 Aralık 2026: Accepted** (Dilara). Admin ekranı #65 ile geldi (`/system-admin/reports`); şikâyet → inceleme → gizleme akışı 360 ve 1280 px'te uçtan uca denendi, öğrenci gizli mesajı "This message was hidden." olarak görüyor. "Açık kararlar" için seçilen en dar varsayılanlar:

- Şikâyet: yalnız konuşmanın tarafı (başlatan öğrenci veya kulübün güncel yöneticisi), karşı tarafın mesajını, bir kez. İsteğe bağlı gerekçe en çok 300 karakter.
- İnceleme rolü: yalnız sistem yöneticisi. Liste içerik göstermez; içerik `POST .../review` ile ve yalnız şikâyet edilen mesaj için açılır (konuşmanın geri kalanı açılmaz). Her şikâyet, inceleme ve karar audit log'a içerik kopyalanmadan yazılır.
- Gizleme: içerik silinmez, `is_hidden` ile tüm yanıtlarda boş döner. Geri alma, bildirim ve itiraz bu dilimde yok.
- Saklama: şikâyet kaydı mesajla birlikte silinir (mesajın 1 yıllık süresi).
- Uçlar ve hata kodları: [ön yüz rehberi](../on-yuz-entegrasyon-rehberi.md). Migration `0007`.
- Eşzamanlılık: karar (`resolve`) kilitleri her zaman kullanıcı → mesaj → şikâyetler (id sırasıyla) sırasıyla alır; aynı mesajın iki şikâyetine aynı anda verilen kararda ikinci istek bekler ve 409 `already_decided` alır, PostgreSQL deadlock'u (500) oluşmaz. PostgreSQL eşzamanlılık testi: `test_concurrent_decisions_on_one_message_do_not_deadlock`.

## Doğrulama ve kabul kriterleri

- **TC-23 / FR-28:** Taraflar erişebilir. İlgisiz kullanıcılar özel içerik veya buna ait sayı alamaz. Sistem yöneticisi göndereni olduğu konuşmaya erişebilir.
- **TC-27 / FR-27:** Yönetici yanıtı zincirde görünür ve gönderen bildirim alır.
- **TC-28 / FR-26:** Boş ve 1001 karakterli mesaj reddedilir. 1/1000 sınırları, oturum kimliği, altıncı gönderimin reddi ve yazma isteğinde CSRF ayrıca sınanır.
- **M13.2, onay sonrasında:** Yetkisiz şikâyet ve vaka dışı erişim reddedilir. Moderasyon kaydı içerik kopyalamaz. Gizleme davranışı onaylanan erişim kurallarına uyar.
