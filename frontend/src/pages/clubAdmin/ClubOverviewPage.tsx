import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap, uploadImage, type Schemas } from "../../api/client";
import EventStatusBadge from "../../components/EventStatusBadge";
import { shortTime } from "../../utils/format";
import ClubAdminShell, { FlashMessage, useAction, type Club } from "./ClubAdminShell";

type Counts = { members: number; pendingApps: number; upcoming: number; awaitingApproval: number };

/** Kulüp paneli özeti (M04, M05, M06): sayılar, yaklaşan etkinlikler, üye alımı ve kulüp bilgisi. */
export default function ClubOverviewPage() {
  const { t } = useTranslation();
  return (
    <ClubAdminShell title={t("pages.clubAdmin")}>
      {(club, reloadClub) => <Overview club={club} reloadClub={reloadClub} />}
    </ClubAdminShell>
  );
}

function Overview({ club, reloadClub }: { club: Club; reloadClub: () => Promise<void> }) {
  const { t } = useTranslation();
  const { busy, msg, run } = useAction();
  const [counts, setCounts] = useState<Counts | null>(null);
  const [upcoming, setUpcoming] = useState<Schemas["EventOut"][]>([]);
  const [details, setDetails] = useState({
    description: club.description,
    website_url: club.website_url ?? "",
  });

  useEffect(() => {
    const path = { params: { path: { club_id: club.id } } };
    Promise.all([
      api.GET("/api/v1/clubs/{club_id}/core-team/applications", {
        params: { ...path.params, query: { status: "pending", size: 1 } },
      }),
      api.GET("/api/v1/events", {
        params: { query: { club_id: club.id, status: "upcoming", size: 100, include_pending: true } },
      }),
    ])
      .then(([a, e]) => {
        const events = unwrap(e).items;
        setCounts({
          members: club.member_count,
          pendingApps: unwrap(a).total,
          upcoming: events.filter((x) => x.is_approved).length,
          awaitingApproval: events.filter((x) => !x.is_approved).length,
        });
        setUpcoming(events.slice(0, 3));
      })
      .catch(() => setCounts(null));
  }, [club.id, club.member_count]);

  const patch = (body: Schemas["ClubUpdate"], text: string) =>
    run(async () => {
      unwrap(await api.PATCH("/api/v1/clubs/{club_id}", { params: { path: { club_id: club.id } }, body }));
      await reloadClub();
      return text;
    });

  const uploadLogo = (file: File | undefined) => {
    if (!file) return;
    void run(async () => {
      await uploadImage("clubs", club.id, file);
      await reloadClub();
      return t("clubAdmin.logoSaved");
    });
  };

  const saveDetails = (e: FormEvent) => {
    e.preventDefault();
    void patch(
      { description: details.description.trim(), website_url: details.website_url.trim() || null },
      t("clubAdmin.detailsSaved"),
    );
  };

  const kpis = counts && [
    { label: t("clubAdmin.kpi.members"), value: counts.members, to: "/club-admin/members" },
    { label: t("clubAdmin.kpi.pendingApps"), value: counts.pendingApps, to: "/club-admin/members" },
    { label: t("clubAdmin.kpi.upcoming"), value: counts.upcoming, to: "/club-admin/events" },
    { label: t("clubAdmin.kpi.awaitingApproval"), value: counts.awaitingApproval, to: "/club-admin/events" },
  ];

  return (
    <>
      <p className="club-admin__club">
        <Link to={`/clubs/${club.id}`} className="admin-item__title">
          {club.name}
        </Link>
        {!club.is_approved && <span className="badge badge--pending">{t("status.pending")}</span>}
      </p>
      {!club.is_approved && <p className="field-hint">{t("clubAdmin.clubPendingHint")}</p>}
      <FlashMessage msg={msg} />

      <section aria-label={t("clubAdmin.statsLabel")}>
        {kpis ? (
          <div className="kpi-grid--club">
            {kpis.map((k) => (
              <Link key={k.label} to={k.to} className="kpi">
                <span className="kpi__value">{k.value}</span>
                <span className="kpi__label">{k.label}</span>
              </Link>
            ))}
          </div>
        ) : (
          <p role="status">{t("common.loading")}</p>
        )}
      </section>

      <section className="panel">
        <div className="panel__heading">
          <h2>{t("clubAdmin.upcoming")}</h2>
          <Link to="/club-admin/events">{t("clubAdmin.allEvents")}</Link>
        </div>
        {upcoming.length === 0 ? (
          <p className="field-hint">{t("clubAdmin.noUpcoming")}</p>
        ) : (
          <ul className="admin-list">
            {upcoming.map((e) => (
              <li key={e.id} className="admin-item admin-item--compact">
                <div className="club-row">
                  <Link to={`/events/${e.id}`} className="admin-item__title">
                    {e.title}
                  </Link>
                  <span className="club-row__meta">
                    {e.event_date} · {shortTime(e.event_time)}
                    {e.location && ` · ${e.location}`}
                  </span>
                  <span className="club-card__meta">
                    {e.is_approved ? (
                      <EventStatusBadge status={e.status} />
                    ) : (
                      <span className="badge badge--pending">{t("status.pending")}</span>
                    )}
                  </span>
                </div>
                {e.is_approved && (
                  <Link to={`/club-admin/events/${e.id}/attendance`} className="btn btn--ghost">
                    {t("clubAdmin.events.attendance")}
                  </Link>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel">
        <h2>{t("clubAdmin.recruitment")}</h2>
        <p className="field-hint">{t("clubAdmin.recruitmentHint")}</p>
        <div className="club-admin__toggles">
          <label className="checkbox">
            <input
              type="checkbox"
              checked={club.is_recruiting}
              disabled={busy}
              onChange={(e) =>
                void patch(
                  { is_recruiting: e.target.checked },
                  e.target.checked ? t("clubAdmin.recruitingOn") : t("clubAdmin.recruitingOff"),
                )
              }
            />
            {t("clubAdmin.recruitingMembers")}
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={club.is_core_team_recruiting}
              disabled={busy}
              onChange={(e) =>
                void patch(
                  { is_core_team_recruiting: e.target.checked },
                  e.target.checked ? t("clubAdmin.coreRecruitingOn") : t("clubAdmin.coreRecruitingOff"),
                )
              }
            />
            {t("clubAdmin.recruitingCore")}
          </label>
        </div>
      </section>

      <section className="panel">
        <h2>{t("clubAdmin.details")}</h2>
        <div className="club-admin__logo">
          {club.logo && <img src={club.logo} alt={t("clubAdmin.logoAlt", { name: club.name })} width={96} height={96} />}
          <label className="field">
            <span>
              {t("clubAdmin.logo")} <small>({t("clubAdmin.logoHint")})</small>
            </span>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              disabled={busy}
              onChange={(e) => {
                uploadLogo(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
        </div>
        <form className="form" onSubmit={saveDetails}>
          <label className="field">
            <span>{t("teams.description")}</span>
            <textarea
              rows={4}
              value={details.description}
              onChange={(e) => setDetails((d) => ({ ...d, description: e.target.value }))}
            />
          </label>
          <label className="field">
            <span>
              {t("systemAdmin.website")} <small>({t("common.optional")})</small>
            </span>
            <input
              type="url"
              placeholder="https://"
              value={details.website_url}
              onChange={(e) => setDetails((d) => ({ ...d, website_url: e.target.value }))}
            />
          </label>
          <div>
            <button type="submit" className="btn btn--primary" disabled={busy}>
              {t("profile.save")}
            </button>
          </div>
        </form>
      </section>
    </>
  );
}
