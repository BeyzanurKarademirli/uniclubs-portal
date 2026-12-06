import { useTranslation } from "react-i18next";
import "./Privacy.css";

/**
 * KVKK aydınlatma metni. Metin ekibin onayladığı Türkçe metindir (docs/kvkk-veri-envanteri.md §3);
 * hukuki metin olduğu için çevrilmez, lang="tr" ile işaretlenir.
 */
export default function PrivacyPage() {
  const { t } = useTranslation();
  return (
    <article className="panel privacy" lang="tr" aria-labelledby="privacy-title">
      <p className="privacy__note" lang="en">
        {t("privacy.note")}
      </p>
      <h1 id="privacy-title">UniClubs Portal Kişisel Verilerin İşlenmesine İlişkin Aydınlatma Metni</h1>
      <h2>Veri sorumlusu</h2>
      <p>
        UniClubs Portal proje ekibi (Fırat Üniversitesi ders projesi). Portal bir ders projesidir; demoda gerçek kişisel
        veri yerine demo hesaplar kullanılır.
      </p>
      <h2>İşlenen veriler</h2>
      <p>
        Ad soyad, e-posta, öğrenci numarası, bölüm, fakülte, sınıf; kulüp üyelikleri, etkinlik kayıtları, yoklama ve
        puanlar; kulübe gönderilen mesajlar; uygulama içi bildirimler; güvenlik amacıyla giriş denemeleri ve işlem
        kayıtlarındaki IP adresi.
      </p>
      <h2>Amaçlar</h2>
      <p>
        Hesabın oluşturulması ve yönetimi, kulüp ve etkinlik işlemleri, katılım sertifikası üretimi ve doğrulanması,
        kulüplere toplu (kişiyi tanımlamayan) istatistik sunulması, bilgi güvenliği ve kötüye kullanımın önlenmesi.
      </p>
      <h2>Aktarım</h2>
      <p>
        Veriler üçüncü kişilere satılmaz. Kulüp yöneticisi yalnız kendi kulübünün kayıt ve üyelik bilgilerini görür.
        Sohbet asistanı etkinse, sohbet penceresine yazılan metin yanıt üretilmesi için Groq Inc. (ABD) hizmetine
        iletilir ve portalda saklanmaz. E-posta bildirimleri, kurulumda tanımlanan e-posta sunucusu (SMTP) üzerinden
        gönderilir.
      </p>
      <h2>Saklama</h2>
      <p>
        Hesap verileri hesap süresince; mesajlar ve işlem kayıtları 1 yıl; bildirimler 90 gün; giriş denemeleri 24 saat;
        e-posta gönderim kayıtları 7 gün (ileti metni gönderilir gönderilmez silinir); doğrulanmamış kayıtlar 7 gün.
        Hesap silindiğinde kişisel veriler anonimleştirilir ve gönderdiğiniz mesajların içeriği silinir (yalnız
        incelemesi süren bir şikâyete konu mesaj, inceleme bitene kadar saklanır); sertifika doğrulama kaydı ad
        içermeden kalır.
      </p>
      <h2>Haklarınız</h2>
      <p>
        KVKK m.11 kapsamındaki haklarınız için proje ekibine başvurabilirsiniz. Profil bilgilerinizi uygulamadan
        düzenleyebilir ve hesabınızı silebilirsiniz.
      </p>
    </article>
  );
}
