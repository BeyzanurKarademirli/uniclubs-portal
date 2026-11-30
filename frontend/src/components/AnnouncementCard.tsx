import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { Schemas } from "../api/client";
import { formatDate } from "../utils/format";

/** Duyuru kartı (M12): tür rozeti, tarih, kulüp bağlantısı, görsel ve içerik. */
export default function AnnouncementCard({
  ann,
  clubName,
  highlighted = false,
}: {
  ann: Schemas["AnnouncementOut"];
  clubName?: string;
  /** Ana sayfa slaytından bu duyuruya gelindiyse vurgulanır. */
  highlighted?: boolean;
}) {
  const { t, i18n } = useTranslation();
  return (
    <article
      className={`card ann-card${highlighted ? " ann-card--highlight" : ""}`}
      id={`announcement-${ann.id}`}
      tabIndex={-1}
      aria-current={highlighted ? "true" : undefined}
    >
      {ann.image && <img className="ann-card__image" src={ann.image} alt="" loading="lazy" />}
      <div className="ann-card__body">
        <p className="club-card__meta">
          <span className={`tag tag--${ann.announcement_type}`}>
            {t(`announcements.types.${ann.announcement_type}`, ann.announcement_type)}
          </span>
          <time className="ann-card__date" dateTime={ann.published_at}>
            {formatDate(ann.published_at, i18n.language)}
          </time>
        </p>
        <h2 className="ann-card__title">{ann.title}</h2>
        {ann.club_id != null && (
          <p className="ann-card__club">
            <Link to={`/clubs/${ann.club_id}`}>{clubName ?? t("announcements.viewClub")}</Link>
          </p>
        )}
        <p className="ann-card__content">{ann.content}</p>
      </div>
    </article>
  );
}
