import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useParams } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import { useApiError } from "../hooks/useApiError";
import { safeUrl, shortTime } from "../utils/format";

type Club = Schemas["ClubOut"];
type Event = Schemas["EventOut"];
type MyApplication = Schemas["MyCoreApplicationOut"];
type Meeting = Schemas["MeetingOut"];

// backend: app/modules/clubs/models.py CORE_TEAM_DEPARTMENTS ile aynı olmalı
const CORE_TEAM_DEPARTMENTS = [
  "Event",
  "Design",
  "Sponsorship",
  "Project",
  "Social Media",
  "Coordinator",
] as const;

/**
 * Kulüp detayı (M02, M03, M05, M17): katıl/ayrıl, web sitesi, çekirdek ekip başvurusu,
 * etkinlikler ve herkese açık toplantı özetleri (FR-35). Üyelik ve üye sayısı kulüp
 * yanıtında gelir (is_member, member_count).
 */
export default function ClubDetailPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const location = useLocation();
  const clubId = Number(useParams().id);

  const [club, setClub] = useState<Club | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [hasProfile, setHasProfile] = useState(false);
  const [applications, setApplications] = useState<MyApplication[]>([]);
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);
  const [department, setDepartment] = useState<string>(CORE_TEAM_DEPARTMENTS[0]);

  const path = { params: { path: { club_id: clubId } } };

  const loadClub = useCallback(async () => {
    try {
      setClub(unwrap(await api.GET("/api/v1/clubs/{club_id}", { params: { path: { club_id: clubId } } })));
    } catch (e) {
      setLoadError(e);
    }
    // Giriş durumu değişince is_member yeniden hesaplanır
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clubId, user]);

  useEffect(() => {
    setLoadError(null);
    void loadClub();
  }, [loadClub]);

  useEffect(() => {
    let active = true;
    setClub(null);
    api
      .GET("/api/v1/clubs/{club_id}/meetings", {
        params: { path: { club_id: clubId }, query: { size: 5 } },
      })
      .then((r) => active && setMeetings(unwrap(r).items))
      .catch(() => active && setMeetings([]));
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

  // Giriş yapmış kullanıcının çekirdek ekip başvuruları (öğrenci profili yoksa 403)
  const loadMine = useCallback(async () => {
    if (!user) {
      setHasProfile(false);
      setApplications([]);
      return;
    }
    try {
      const apps = unwrap(
        await api.GET("/api/v1/students/me/core-team-applications", {
          params: { query: { club_id: clubId, size: 100 } },
        }),
      );
      setHasProfile(true);
      setApplications(apps.items);
    } catch {
      // Öğrenci profili olmayan hesaplar için üyelik bölümü gösterilmez
      setHasProfile(false);
      setApplications([]);
    }
  }, [user, clubId]);

  useEffect(() => {
    void loadMine();
  }, [loadMine]);

  async function act(action: () => Promise<void>, success: string) {
    setMessage(null);
    setBusy(true);
    let result: { kind: "error" | "success"; text: string };
    try {
      await action();
      result = { kind: "success", text: success };
    } catch (e) {
      result = { kind: "error", text: errorText(e) };
    }
    await Promise.all([loadMine(), loadClub()]);
    setMessage(result);
    setBusy(false);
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
  const isMember = user && hasProfile ? (club.is_member ?? null) : null;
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
            <span className="field-hint">{t("home.members", { count: club.member_count })}</span>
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
        {user && (
          <Link to={`/messages?club=${club.id}`} className="btn btn--ghost">
            {t("clubDetail.message")}
          </Link>
        )}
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
                    {e.event_date} · {shortTime(e.event_time)}
                  </span>
                  <span className="event-list__title">{e.title}</span>
                  <span className="event-list__place">{e.location}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {meetings.length > 0 && (
        <section className="panel">
          <h2>{t("clubDetail.meetings")}</h2>
          <ul className="plain-list">
            {meetings.map((m) => (
              <li key={m.id}>
                <details>
                  <summary>
                    {m.meeting_date} · {m.title}
                  </summary>
                  <p className="club-detail__desc">{m.content}</p>
                </details>
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
