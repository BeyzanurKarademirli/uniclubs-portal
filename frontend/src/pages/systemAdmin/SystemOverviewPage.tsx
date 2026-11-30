import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap } from "../../api/client";
import { useApiError } from "../../hooks/useApiError";
import { formatDateTime } from "../../utils/format";
import PendingEvents from "./PendingEvents";
import SystemAdminNav from "./SystemAdminNav";
import { usePending } from "./pending";
import { useAllClubs } from "./useClubNames";
import "../../styles/admin.css";
import "./SystemAdmin.css";

/** GET /admin/stats (backend şemasız döndürür; app/modules/admin/service.py). */
type AdminStats = {
  users: { total: number; students: number; club_managers: number; admins: number };
  clubs: { total: number; approved: number; pending: number };
  events: { total: number; approved: number; pending: number };
  registrations: number;
  attendances: number;
  certificates: number;
  recent_registrations: { student: string; event: string; registered_at: string }[];
};

/** Sistem paneli genel bakış (M24): sayılar, onay bekleyenler, son kayıtlar. */
export default function SystemOverviewPage() {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [error, setError] = useState<unknown>(null);
  const { pending, reload } = usePending();
  const { names } = useAllClubs();

  const loadStats = () =>
    api
      .GET("/api/v1/admin/stats")
      .then((r) => setStats(unwrap(r) as unknown as AdminStats))
      .catch(setError);

  useEffect(() => {
    void loadStats();
  }, []);

  const onChange = async () => {
    await Promise.all([reload(), loadStats()]);
  };

  return (
    <section>
      <h1>{t("pages.systemAdmin")}</h1>
      <SystemAdminNav />
      {error ? <p className="alert alert--error">{errorText(error)}</p> : null}

      {stats && (
        <div className="kpi-grid kpi-grid--admin" aria-label={t("systemAdmin.statsLabel")} role="region">
          <Stat value={stats.users.students} label={t("systemAdmin.kpi.students")} />
          <Stat value={stats.clubs.approved} label={t("systemAdmin.kpi.clubs")} />
          <Stat value={stats.events.approved} label={t("systemAdmin.kpi.events")} />
          <Stat value={stats.registrations} label={t("systemAdmin.kpi.registrations")} />
          <Stat value={stats.attendances} label={t("systemAdmin.kpi.attendances")} />
          <Stat value={stats.certificates} label={t("systemAdmin.kpi.certificates")} />
        </div>
      )}

      <section className="panel">
        <h2>
          {t("systemAdmin.pendingEvents")}{" "}
          {pending && pending.events.length > 0 && (
            <span className="badge badge--pending">{pending.events.length}</span>
          )}
        </h2>
        {pending ? (
          <PendingEvents events={pending.events} clubNames={names} onChange={onChange} />
        ) : (
          <p role="status">{t("common.loading")}</p>
        )}
      </section>

      {pending && pending.clubs.length > 0 && (
        <section className="panel">
          <h2>{t("systemAdmin.pendingClubs")}</h2>
          <p className="field-hint">
            <Link to="/system-admin/clubs">
              {t("systemAdmin.pendingClubsLink", { count: pending.clubs.length })}
            </Link>
          </p>
        </section>
      )}

      {stats && stats.recent_registrations.length > 0 && (
        <section className="panel">
          <h2>{t("systemAdmin.recent")}</h2>
          <ul className="admin-list">
            {stats.recent_registrations.map((r, i) => (
              <li key={i} className="admin-item admin-item--compact">
                <span>
                  <strong>{r.student}</strong> → {r.event}
                </span>
                <time className="field-hint" dateTime={r.registered_at}>
                  {formatDateTime(r.registered_at, i18n.language)}
                </time>
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}

function Stat({ value, label }: { value: number; label: string }) {
  return (
    <div className="kpi">
      <span className="kpi__value">{value}</span>{" "}
      <span className="kpi__label">{label}</span>
    </div>
  );
}
