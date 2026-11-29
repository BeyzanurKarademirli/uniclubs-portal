import { Link } from "react-router";
import { useTranslation } from "react-i18next";

// M14: istatistik kartları, duyuru/etkinlik slaytı ve katıldığım kulüpler sonra eklenecek.
export default function HomePage() {
  const { t } = useTranslation();
  return (
    <section className="hero">
      <h1>{t("pages.home.title")}</h1>
      <p className="hero__lead">{t("pages.home.lead")}</p>
      <Link to="/clubs" className="btn btn--primary">
        {t("nav.clubs")}
      </Link>
    </section>
  );
}
