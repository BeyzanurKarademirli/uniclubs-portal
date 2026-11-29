import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useParams } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import { useApiError } from "../hooks/useApiError";

type Club = Schemas["ClubOut"];
type Event = Schemas["EventOut"];
type MyApplication = Schemas["MyCoreApplicationOut"];

// backend: app/modules/clubs/models.py CORE_TEAM_DEPARTMENTS ile aynı olmalı
const CORE_TEAM_DEPARTMENTS = [
  "Event",
  "Design",
  "Sponsorship",
  "Project",
  "Social Media",
  "Coordinator",
] as const;

/** Yalnızca http/https bağlantılar gösterilir (FR-07). */
function safeUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}

/** Kulüp detayı (M02, M03, M05): katıl/ayrıl, web sitesi, çekirdek ekip başvurusu, etkinlikler. */
export default function ClubDetailPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const location = useLocation();
  const clubId = Number(useParams().id);

  const [club, setClub] = useState<Club | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [isMember, setIsMember] = useState<boolean | null>(null);
  const [applications, setApplications] = useState<MyApplication[]>([]);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);
  const [department, setDepartment] = useState<string>(CORE_TEAM_DEPARTMENTS[0]);

  const path = { params: { path: { club_id: clubId } } };

  useEffect(() => {
    let active = true;
    setClub(null);
    setLoadError(null);
    api
      .GET("/api/v1/clubs/{club_id}", { params: { path: { club_id: clubId } } })
      .then((r) => active && setClub(unwrap(r)))
      .catch((e) => active && setLoadError(e));
    api
      .GET("/api/v1/events", {
        params: { query: { club_id: clubId, status: "upcoming", size: 5 } },
      })
      .then((r) => active && setEvents(unwrap(r).items))
      .catch(() => active && setEvents([]));
    return () => {
      active = false;
    };
  }, [clubId]);

  // Giriş yapmış kullanıcının üyeliği ve çekirdek ekip başvuruları
  const loadMine = useCallback(async () => {
    if (!user) {
      setIsMember(null);
      setApplications([]);
      return;
    }
    try {
      const [clubs, apps] = await Promise.all([
        api.GET("/api/v1/students/me/clubs", { params: { query: { size: 100 } } }).then(unwrap),
        api
          .GET("/api/v1/students/me/core-team-applications", { params: { query: { size: 100 } } })
          .then(unwrap),
      ]);
      setIsMember(clubs.items.some((c) => c.id === clubId));
      setApplications(apps.items.filter((a) => a.club_id === clubId));
    } catch {
      // Öğrenci profili olmayan hesaplar (ör. admin) için üyelik bölümü gösterilmez
      setIsMember(null);
      setApplications([]);
    }
  }, [user, clubId]);

  useEffect(() => {
    void loadMine();
  }, [loadMine]);

  async function act(action: () => Promise<void>, success: string) {
    setMessage(null);
    setBusy(true);
    try {
      await action();
      setMessage({ kind: "success", text: success });
      await loadMine();
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  const join = () =>
    act(async () => {
      unwrap(await api.POST("/api/v1/clubs/{club_id}/join", path));
    }, t("clubDetail.joined"));

  const leave = () => {
    if (!window.confirm(t("clubDetail.leaveConfirm"))) return;
    void act(async () => {
      unwrap(await api.DELETE("/api/v1/clubs/{club_id}/membership", path));
    }, t("clubDetail.left"));
  };

  const apply = (e: FormEvent, selected: string) => {
    e.preventDefault();
    void act(async () => {
      unwrap(
        await api.POST("/api/v1/clubs/{club_id}/core-team/apply", { ...path, body: { department: selected } }),
      );
    }, t("clubDetail.applied"));
  };

  if (loadError) {
    const notFound = loadError instanceof ApiError && loadError.status === 404;
    return (
      <EmptyState
        title={notFound ? t("clubDetail.notFound") : errorText(loadError)}
        action={
          <Link to="/clubs" className="btn btn--primary">
            {t("clubDetail.backToClubs")}
          </Link>
        }
      />
    );
  }
  if (!club) return <p role="status">{t("common.loading")}</p>;

  const website = safeUrl(club.website_url);
  const appliedDepartments = new Set(applications.map((a) => a.department));
  const openDepartments = CORE_TEAM_DEPARTMENTS.filter((d) => !appliedDepartments.has(d));
  // Seçili birime zaten başvurulduysa başvurulmamış ilk birim seçilir
  const selectedDepartment = appliedDepartments.has(department)
    ? (openDepartments[0] ?? department)
    : department;

  return (
    <article className="club-detail">
      <Link to="/clubs" className="back-link">
        ← {t("clubDetail.backToClubs")}
      </Link>

      <header className="club-detail__header">
        {club.logo ? (
          <img className="club-detail__logo" src={club.logo} alt="" />
        ) : (
          <span className="club-detail__logo club-card__logo--placeholder" aria-hidden="true">
            {club.name
              .split(/\s+/)
              .slice(0, 2)
              .map((w) => w[0]?.toLocaleUpperCase("tr"))
              .join("")}
          </span>
        )}
        <div>
          <h1>{club.name}</h1>
          <p className="club-card__meta">
            <span className="tag">{club.category}</span>
            {club.is_recruiting && (
              <span className="badge badge--registered">{t("clubs.recruiting")}</span>
            )}
          </p>
        </div>
      </header>

      {club.description && <p className="club-detail__desc">{club.description}</p>}

      {message && (
        <p
          className={`alert alert--${message.kind}`}
          role={message.kind === "error" ? "alert" : "status"}
        >
          {message.text}
        </p>
      )}

      <div className="club-detail__actions">
        {!user ? (
          <Link to="/login" state={{ from: location.pathname }} className="btn btn--primary">
            {t("clubDetail.loginToJoin")}
          </Link>
        ) : isMember === true ? (
          <>
            <span className="badge badge--registered">{t("clubDetail.member")}</span>
            <button type="button" className="btn btn--ghost" onClick={leave} disabled={busy}>
              {t("clubDetail.leave")}
            </button>
          </>
        ) : isMember === false ? (
          <button type="button" className="btn btn--primary" onClick={join} disabled={busy}>
            {t("clubDetail.join")}
          </button>
        ) : null}
        {website && (
          <a className="btn btn--ghost" href={website} target="_blank" rel="noopener noreferrer">
            {t("clubDetail.website")}
            <span className="visually-hidden"> ({t("common.opensInNewTab")})</span>
          </a>
        )}
      </div>

      {user && isMember !== null && club.is_core_team_recruiting && (
        <section className="panel">
          <h2>{t("clubDetail.coreTeamTitle")}</h2>
          <p className="field-hint">{t("clubDetail.coreTeamText")}</p>
          {applications.length > 0 && (
            <ul className="plain-list">
              {applications.map((a) => (
                <li key={a.id}>
                  {a.department}:{" "}
                  <span
                    className={`badge badge--${a.status === "approved" ? "registered" : a.status === "rejected" ? "ended" : "pending"}`}
                  >
                    {t(`clubDetail.applicationStatus.${a.status}`)}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {openDepartments.length > 0 && (
            <form
              className="form form--inline"
              onSubmit={(e) => apply(e, selectedDepartment)}
            >
              <label className="field">
                <span>{t("clubDetail.department")}</span>
                <select
                  value={selectedDepartment}
                  onChange={(e) => setDepartment(e.target.value)}
                >
                  {openDepartments.map((d) => (
                    <option key={d} value={d}>
                      {d}
                    </option>
                  ))}
                </select>
              </label>
              <button type="submit" className="btn btn--primary" disabled={busy}>
                {t("clubDetail.apply")}
              </button>
            </form>
          )}
        </section>
      )}

      <section className="panel">
        <h2>{t("clubDetail.upcomingEvents")}</h2>
        {events.length === 0 ? (
          <p className="field-hint">{t("clubDetail.noEvents")}</p>
        ) : (
          <ul className="event-list">
            {events.map((e) => (
              <li key={e.id}>
                <Link to={`/events/${e.id}`} className="event-list__item">
                  <span className="event-list__date">
                    {e.event_date} · {e.event_time.slice(0, 5)}
                  </span>
                  <span className="event-list__title">{e.title}</span>
                  <span className="event-list__place">{e.location}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </article>
  );
}
