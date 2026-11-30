import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EventCard from "../components/EventCard";
import Stars from "../components/Stars";
import { formatDate } from "../utils/format";
import "./home/Home.css";

/** GET /stats/home yanıtı (backend şemasız döndürür; app/modules/stats/service.py). */
type HomeStats = {
  counts: { clubs: number; upcoming_events: number; students: number };
  top_rated_events: { id: number; title: string; average_rating: number; rating_count: number }[];
  popular_events: { id: number; title: string; registrations: number }[];
  top_rated_clubs: { id: number; name: string; average_rating: number; rating_count: number }[];
  popular_clubs: { id: number; name: string; members: number }[];
  slides: { id: number; title: string; type: string; image: string | null; published_at: string }[];
};

/** Ana sayfa (M14): istatistik kartları, duyuru slaytı, yaklaşan etkinlikler, kulüplerim. */
export default function HomePage() {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const [stats, setStats] = useState<HomeStats | null>(null);
  const [upcoming, setUpcoming] = useState<Schemas["EventOut"][] | null>(null);
  const [myClubs, setMyClubs] = useState<Schemas["ClubOut"][]>([]);

  useEffect(() => {
    api
      .GET("/api/v1/stats/home")
      .then((r) => setStats(unwrap(r) as unknown as HomeStats))
      .catch(() => setStats(null));
    api
      .GET("/api/v1/events", { params: { query: { status: "upcoming", size: 3 } } })
      .then((r) => setUpcoming(unwrap(r).items))
      .catch(() => setUpcoming([]));
  }, []);

  useEffect(() => {
    if (!user) return setMyClubs([]);
    api
      .GET("/api/v1/students/me/clubs", { params: { query: { size: 20 } } })
      .then((r) => setMyClubs(unwrap(r).items))
      .catch(() => setMyClubs([]));
  }, [user]);

  return (
    <>
      <section className="hero">
        <h1>{user ? t("home.welcomeBack", { name: user.full_name ?? "" }) : t("pages.home.title")}</h1>
        <p className="hero__lead">{t("pages.home.lead")}</p>
        <div className="hero__actions">
          <Link to="/events" className="btn btn--primary">
            {t("home.browseEvents")}
          </Link>
          <Link to="/clubs" className="btn btn--ghost">
            {t("home.browseClubs")}
          </Link>
        </div>
      </section>

      {stats && (
        <section aria-label={t("home.statsLabel")} className="kpi-grid">
          <Kpi value={stats.counts.clubs} label={t("home.kpi.clubs")} to="/clubs" />
          <Kpi value={stats.counts.upcoming_events} label={t("home.kpi.events")} to="/events" />
          <Kpi value={stats.counts.students} label={t("home.kpi.students")} />
        </section>
      )}

      {stats && stats.slides.length > 0 && (
        <section className="panel" aria-labelledby="home-news">
          <div className="page-heading">
            <h2 id="home-news">{t("home.news")}</h2>
            <Link to="/announcements">{t("home.allAnnouncements")}</Link>
          </div>
          <ul className="slides" aria-label={t("home.news")}>
            {stats.slides.map((s) => (
              <li key={s.id} className="slide">
                <Link to={`/announcements#announcement-${s.id}`} className="slide__link">
                  {s.image && <img className="slide__image" src={s.image} alt="" loading="lazy" />}
                  <span className={`tag tag--${s.type}`}>
                    {t(`announcements.types.${s.type}`, s.type)}
                  </span>
                  <span className="slide__title">{s.title}</span>
                  <time className="slide__date" dateTime={s.published_at}>
                    {formatDate(s.published_at, i18n.language)}
                  </time>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {user && myClubs.length > 0 && (
        <section className="panel">
          <h2>{t("home.myClubs")}</h2>
          <ul className="chip-list">
            {myClubs.map((c) => (
              <li key={c.id}>
                <Link to={`/clubs/${c.id}`} className="chip">
                  {c.name}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="panel">
        <div className="page-heading">
          <h2>{t("home.upcoming")}</h2>
          <Link to="/events">{t("home.allEvents")}</Link>
        </div>
        {upcoming === null ? (
          <p role="status">{t("common.loading")}</p>
        ) : upcoming.length === 0 ? (
          <p className="field-hint">{t("events.empty.upcoming")}</p>
        ) : (
          <div className="card-grid">
            {upcoming.map((e) => (
              <EventCard key={e.id} event={e} />
            ))}
          </div>
        )}
      </section>

      {stats && (stats.top_rated_events.length > 0 || stats.popular_clubs.length > 0) && (
        <section className="panel home-highlights">
          {stats.top_rated_events.length > 0 && (
            <div>
              <h2>{t("home.topRated")}</h2>
              <ol className="rank-list">
                {stats.top_rated_events.map((e) => (
                  <li key={e.id}>
                    <Link to={`/events/${e.id}`}>{e.title}</Link>
                    <Stars average={e.average_rating} count={e.rating_count} />
                  </li>
                ))}
              </ol>
            </div>
          )}
          {stats.popular_clubs.length > 0 && (
            <div>
              <h2>{t("home.popularClubs")}</h2>
              <ol className="rank-list">
                {stats.popular_clubs.map((c) => (
                  <li key={c.id}>
                    <Link to={`/clubs/${c.id}`}>{c.name}</Link>
                    <span className="field-hint">{t("home.members", { count: c.members })}</span>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </section>
      )}
    </>
  );
}

/** KPI kartı (doküman Bölüm 14: ortak bileşen). */
function Kpi({ value, label, to }: { value: number; label: string; to?: string }) {
  const body = (
    <>
      <span className="kpi__value">{value}</span>{" "}
      <span className="kpi__label">{label}</span>
    </>
  );
  return to ? (
    <Link to={to} className="kpi">
      {body}
    </Link>
  ) : (
    <div className="kpi">{body}</div>
  );
}
