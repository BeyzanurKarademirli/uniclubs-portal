import { useEffect, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EventCard from "../components/EventCard";
import Stars from "../components/Stars";
import { formatDate } from "../utils/format";
import "./home/Home.css";

type HomeStats = Schemas["HomeStats"];

/**
 * Ana sayfa (M14, FR-29): istatistik kartları, duyuru slaytı, yaklaşan etkinlikler, kulüplerim
 * ve dört sıralama (en yüksek puanlı/popüler etkinlik ve kulüp, ilk 3).
 */
export default function HomePage() {
  const { t, i18n } = useTranslation();
  const { user } = useAuth();
  const [stats, setStats] = useState<HomeStats | null>(null);
  const [upcoming, setUpcoming] = useState<Schemas["EventOut"][] | null>(null);
  const [myClubs, setMyClubs] = useState<Schemas["ClubOut"][]>([]);

  useEffect(() => {
    api
      .GET("/api/v1/stats/home")
      .then((r) => setStats(unwrap(r)))
      .catch(() => setStats(null));
    api
      .GET("/api/v1/events", {
        params: { query: { status: "upcoming", size: 3 } },
      })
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
        <h1>
          {user
            ? t("home.welcomeBack", { name: user.full_name ?? "" })
            : t("pages.home.title")}
        </h1>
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
          <Kpi
            value={stats.counts.clubs}
            label={t("home.kpi.clubs")}
            to="/clubs"
          />
          <Kpi
            value={stats.counts.upcoming_events}
            label={t("home.kpi.events")}
            to="/events"
          />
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
                <Link
                  to={`/announcements#announcement-${s.id}`}
                  className="slide__link"
                >
                  {s.image && (
                    <img
                      className="slide__image"
                      src={s.image}
                      alt=""
                      loading="lazy"
                    />
                  )}
                  <span className={`tag tag--${s.type}`}>
                    {t(`announcements.types.${s.type}`, s.type)}
                  </span>
                  <span className="slide__title">{s.title}</span>
                  {s.published_at && (
                    <time className="slide__date" dateTime={s.published_at}>
                      {formatDate(s.published_at, i18n.language)}
                    </time>
                  )}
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

      {stats &&
        (stats.top_rated_events.length > 0 ||
          stats.popular_events.length > 0 ||
          stats.top_rated_clubs.length > 0 ||
          stats.popular_clubs.length > 0) && (
          <section className="panel home-highlights">
            <RankList
              title={t("home.topRated")}
              items={stats.top_rated_events.map((e) => ({
                id: e.id,
                to: `/events/${e.id}`,
                name: e.title,
                extra: (
                  <Stars average={e.average_rating} count={e.rating_count} />
                ),
              }))}
            />
            <RankList
              title={t("home.popularEvents")}
              items={stats.popular_events.map((e) => ({
                id: e.id,
                to: `/events/${e.id}`,
                name: e.title,
                extra: (
                  <span className="field-hint">
                    {t("home.registrations", { count: e.registrations })}
                  </span>
                ),
              }))}
            />
            <RankList
              title={t("home.topRatedClubs")}
              items={stats.top_rated_clubs.map((c) => ({
                id: c.id,
                to: `/clubs/${c.id}`,
                name: c.name,
                extra: (
                  <Stars average={c.average_rating} count={c.rating_count} />
                ),
              }))}
            />
            <RankList
              title={t("home.popularClubs")}
              items={stats.popular_clubs.map((c) => ({
                id: c.id,
                to: `/clubs/${c.id}`,
                name: c.name,
                extra: (
                  <span className="field-hint">
                    {t("home.members", { count: c.members })}
                  </span>
                ),
              }))}
            />
          </section>
        )}
    </>
  );
}

/** İlk 3 sıralama listesi; boşsa hiç gösterilmez. */
function RankList({
  title,
  items,
}: {
  title: string;
  items: { id: number; to: string; name: string; extra: ReactNode }[];
}) {
  if (items.length === 0) return null;
  return (
    <div>
      <h2>{title}</h2>
      <ol className="rank-list">
        {items.map((i) => (
          <li key={i.id}>
            <Link to={i.to}>{i.name}</Link>
            {i.extra}
          </li>
        ))}
      </ol>
    </div>
  );
}

/** KPI kartı (doküman Bölüm 14: ortak bileşen). */
function Kpi({
  value,
  label,
  to,
}: {
  value: number;
  label: string;
  to?: string;
}) {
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
