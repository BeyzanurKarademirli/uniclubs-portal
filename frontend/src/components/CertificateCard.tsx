import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { Schemas } from "../api/client";

/** Sertifika kartı (M10): PDF indirme ve herkese açık doğrulama bağlantısı. */
export default function CertificateCard({ cert }: { cert: Schemas["CertOut"] }) {
  const { t } = useTranslation();
  return (
    <article className="card cert-card">
      <p className="cert-card__eyebrow">{t("certificates.eyebrow")}</p>
      <h3 className="cert-card__title">{cert.event_title}</h3>
      <p className="cert-card__date">{cert.event_date}</p>
      <p className="cert-card__code">
        {t("certificates.code")}: <code>{cert.code}</code>
      </p>
      <div className="cert-card__actions">
        <a className="btn btn--primary" href={cert.download_url} download>
          {t("certificates.download")}
        </a>
        <Link className="btn btn--ghost" to={`/certificates/verify/${encodeURIComponent(cert.code)}`}>
          {t("certificates.verifyLink")}
        </Link>
      </div>
    </article>
  );
}
