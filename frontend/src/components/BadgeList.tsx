import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, unwrap, type Schemas } from "../api/client";
import { formatDate } from "../utils/format";
import "./BadgeList.css";

/** Rozet kodu → simge (backend yalnız katalog anahtarı verir; simge ekranda eşlenir). */
const ICONS: Record<string, string> = {
  first_step: "👣",
  regular: "🎟️",
  campus_star: "🌟",
  critic: "💬",
  team_spirit: "🤝",
};

/** Profilde rozetler (M22). Öğrenci profili olmayan hesapta (403 no_student_profile) hiç görünmez. */
export default function BadgeList() {
  const { t, i18n } = useTranslation();
  const [badges, setBadges] = useState<Schemas["BadgeOut"][] | null>(null);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    api
      .GET("/api/v1/students/me/badges", { params: { query: { page: 1, size: 50 } } })
      .then((r) => setBadges(unwrap(r).items))
      .catch((e) => {
        if (e instanceof ApiError && e.code === "no_student_profile") setHidden(true);
        else setBadges([]);
      });
  }, []);

  if (hidden) return null;
  return (
    <section className="panel badges">
      <h2>{t("badges.title")}</h2>
      {!badges ? (
        <p role="status">{t("common.loading")}</p>
      ) : badges.length === 0 ? (
        <p className="field-hint">{t("badges.empty")}</p>
      ) : (
        <ul className="badge-list">
          {badges.map((b) => (
            <li key={b.code} className="badge-item">
              <span className="badge-item__icon" aria-hidden="true">
                {ICONS[b.code] ?? "🏅"}
              </span>
              <span className="badge-item__body">
                <strong>{b.name}</strong>
                <span>{b.description}</span>
                <time dateTime={b.awarded_at}>{formatDate(b.awarded_at, i18n.language)}</time>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
