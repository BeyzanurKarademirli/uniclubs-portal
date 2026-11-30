import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import CertificateCard from "../components/CertificateCard";
import EmptyState from "../components/EmptyState";
import { shortTime } from "../utils/format";

type Reg = Schemas["MyRegOut"];
type Data = {
  regs: Reg[];
  certs: Schemas["CertOut"][];
  clubs: Schemas["ClubOut"][];
  apps: Schemas["MyCoreApplicationOut"][];
};

const ALL = { params: { query: { size: 100 } } };

/** Öğrenci paneli (M01, M10): etkinliklerim, sertifikalarım, kulüplerim, başvurularım. */
export default function DashboardPage() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const [data, setData] = useState<Data | null>(null);
  const [noProfile, setNoProfile] = useState(false);

  useEffect(() => {
    let active = true;
    // Biri başarısız olsa da diğer bölümler gösterilir
    const safe = <T,>(p: Promise<{ items: T[] }>) => p.then((r) => r.items).catch(() => null);
    Promise.all([
      safe(api.GET("/api/v1/students/me/registrations", ALL).then(unwrap)),
      safe(api.GET("/api/v1/certificates/me", ALL).then(unwrap)),
      safe(api.GET("/api/v1/students/me/clubs", ALL).then(unwrap)),
      safe(api.GET("/api/v1/students/me/core-team-applications", ALL).then(unwrap)),
    ]).then(([regs, certs, clubs, apps]) => {
      if (!active) return;
      if (regs === null && clubs === null) setNoProfile(true);
      setData({ regs: regs ?? [], certs: certs ?? [], clubs: clubs ?? [], apps: apps ?? [] });
    });
    return () => {
      active = false;
    };
  }, []);

  if (!data) return <p role="status">{t("common.loading")}</p>;

  const registered = data.regs.filter((r) => r.status === "registered");
  const upcoming = registered.filter((r) => r.event_status !== "past");
  const past = registered.filter((r) => r.event_status === "past");
  // Bekleme sıraları (FR-17): yalnızca başlamamış etkinlikler; sıra numarasıyla
  const waiting = data.regs.filter((r) => r.status === "waiting" && r.event_status === "upcoming");

  return (
    <section className="dashboard">
      <div className="page-heading">
        <h1>{t("dashboard.hello", { name: user?.full_name ?? user?.email })}</h1>
        <Link to="/profile">{t("dashboard.editProfile")}</Link>
      </div>

      {noProfile && <p className="alert alert--error">{t("dashboard.noProfile")}</p>}

      <section className="panel">
        <h2>{t("dashboard.upcoming")}</h2>
        {upcoming.length === 0 ? (
          <EmptyState
            title={t("dashboard.noUpcoming")}
            action={
              <Link to="/events" className="btn btn--primary">
                {t("dashboard.browseEvents")}
              </Link>
            }
          />
        ) : (
          <RegList regs={upcoming} />
        )}
      </section>

      {waiting.length > 0 && (
        <section className="panel">
          <h2>{t("dashboard.waitlist")}</h2>
          <RegList regs={waiting} />
        </section>
      )}

      <section className="panel">
        <h2>{t("dashboard.certificates")}</h2>
        {data.certs.length === 0 ? (
          <p className="field-hint">{t("dashboard.noCertificates")}</p>
        ) : (
          <div className="card-grid">
            {data.certs.map((c) => (
              <CertificateCard key={c.code} cert={c} />
            ))}
          </div>
        )}
      </section>

      {past.length > 0 && (
        <section className="panel">
          <h2>{t("dashboard.past")}</h2>
          <RegList regs={past} />
        </section>
      )}

      <section className="panel">
        <h2>{t("dashboard.clubs")}</h2>
        {data.clubs.length === 0 ? (
          <p className="field-hint">
            {t("dashboard.noClubs")} <Link to="/clubs">{t("dashboard.browseClubs")}</Link>
          </p>
        ) : (
          <ul className="chip-list">
            {data.clubs.map((c) => (
              <li key={c.id}>
                <Link to={`/clubs/${c.id}`} className="chip">
                  {c.name}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {data.apps.length > 0 && (
        <section className="panel">
          <h2>{t("dashboard.applications")}</h2>
          <ul className="plain-list">
            {data.apps.map((a) => (
              <li key={a.id}>
                <Link to={`/clubs/${a.club_id}`}>{a.club_name}</Link> · {a.department}:{" "}
                <span
                  className={`badge badge--${a.status === "approved" ? "registered" : a.status === "rejected" ? "ended" : "pending"}`}
                >
                  {t(`clubDetail.applicationStatus.${a.status}`)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}

function RegList({ regs }: { regs: Reg[] }) {
  const { t } = useTranslation();
  return (
    <ul className="event-list">
      {regs.map((r) => (
        <li key={r.event_id}>
          <Link to={`/events/${r.event_id}`} className="event-list__item">
            <span className="event-list__date">
              {r.event_date} · {shortTime(r.event_time)}
            </span>
            <span className="event-list__title">{r.title}</span>
            <span className="event-list__place">
              {r.status === "waiting"
                ? t("status.waiting", { position: r.position ?? "" })
                : r.event_status === "ongoing"
                ? t("events.status.ongoing")
                : r.event_status === "past"
                  ? r.attended
                    ? t("dashboard.attended")
                    : t("dashboard.notAttended")
                  : t("dashboard.registered")}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
