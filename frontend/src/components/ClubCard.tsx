import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import type { Schemas } from "../api/client";

type Club = Schemas["ClubOut"];

function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toLocaleUpperCase("tr"))
    .join("");
}

/** Kulüp kartı (doküman Bölüm 14: ortak bileşen). */
export default function ClubCard({ club }: { club: Club }) {
  const { t } = useTranslation();
  return (
    <article className="card club-card">
      <Link to={`/clubs/${club.id}`} className="club-card__link">
        {club.logo ? (
          <img className="club-card__logo" src={club.logo} alt="" loading="lazy" />
        ) : (
          <span className="club-card__logo club-card__logo--placeholder" aria-hidden="true">
            {initials(club.name)}
          </span>
        )}
        <div className="club-card__body">
          <h2 className="club-card__name">{club.name}</h2>
          <p className="club-card__meta">
            <span className="tag">{club.category}</span>
            {club.is_recruiting && (
              <span className="badge badge--registered">{t("clubs.recruiting")}</span>
            )}
          </p>
          {club.description && <p className="club-card__desc">{club.description}</p>}
        </div>
      </Link>
    </article>
  );
}
