import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useParams } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import EventRatings from "../components/EventRatings";
import EventStatusBadge from "../components/EventStatusBadge";
import Stars from "../components/Stars";
import StatusBadge from "../components/StatusBadge";
import { useApiError } from "../hooks/useApiError";
import { useEvent } from "../hooks/useEvent";
import { safeUrl, shortTime } from "../utils/format";

/** Öğrencinin bu etkinlikteki durumu. null = öğrenci profili yok / giriş yapılmamış. */
type MyStatus =
  | { kind: "none" }
  | { kind: "registered"; attended: boolean }
  | { kind: "waiting"; position: number };

/**
 * Etkinlik detayı (M06-M08, M19): kayıt, iptal, bekleme listesi.
 * Her sayfada tek birincil eylem (Bölüm 14, ilke 2).
 */
export default function EventDetailPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const location = useLocation();
  const eventId = Number(useParams().id);
  const { event, error: loadError, reload } = useEvent(eventId);
  const [club, setClub] = useState<Schemas["ClubOut"] | null>(null);
  const [mine, setMine] = useState<MyStatus | null>(null);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);

  const path = { params: { path: { event_id: eventId } } };

  const clubId = event?.club_id;
  useEffect(() => {
    if (clubId === undefined) return;
    api
      .GET("/api/v1/clubs/{club_id}", { params: { path: { club_id: clubId } } })
      .then((r) => setClub(unwrap(r)))
      .catch(() => setClub(null));
  }, [clubId]);

  const loadMine = useCallback(async () => {
    if (!user) return setMine(null);
    try {
      const [regs, wait] = await Promise.all([
        api.GET("/api/v1/students/me/registrations", { params: { query: { size: 100 } } }).then(unwrap),
        api.GET("/api/v1/events/{event_id}/waitlist/me", path).then(unwrap),
      ]);
      const reg = regs.items.find((r) => r.event_id === eventId);
      if (reg) setMine({ kind: "registered", attended: reg.attended });
      else if (wait.position != null) setMine({ kind: "waiting", position: wait.position });
      else setMine({ kind: "none" });
    } catch {
      setMine(null); // ör. öğrenci profili olmayan sistem yöneticisi
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, eventId]);

  useEffect(() => {
    void loadMine();
  }, [loadMine]);

  async function act(action: () => Promise<string>) {
    setMessage(null);
    setBusy(true);
    let result: { kind: "error" | "success"; text: string };
    try {
      result = { kind: "success", text: await action() };
    } catch (e) {
      result = { kind: "error", text: errorText(e) };
    }
    // Mesaj, düğmeler yeni duruma geçtikten sonra gösterilir (ara durumda eski düğme görünmesin)
    await loadMine();
    setMessage(result);
    setBusy(false);
  }

  const register = () =>
    act(async () => {
      const r = unwrap(await api.POST("/api/v1/events/{event_id}/registrations", path));
      return r.status === "waiting"
        ? t("eventDetail.addedToWaitlist", { position: r.position ?? 0 })
        : t("eventDetail.registered");
    });

  const cancel = () => {
    if (!window.confirm(t("eventDetail.cancelConfirm"))) return;
    void act(async () => {
      unwrap(await api.DELETE("/api/v1/events/{event_id}/registrations/me", path));
      return t("eventDetail.cancelled");
    });
  };

  const leaveWaitlist = () =>
    act(async () => {
      unwrap(await api.DELETE("/api/v1/events/{event_id}/waitlist/me", path));
      return t("eventDetail.leftWaitlist");
    });

  if (loadError) {
    const notFound = loadError instanceof ApiError && loadError.status === 404;
    return (
      <EmptyState
        title={notFound ? t("eventDetail.notFound") : errorText(loadError)}
        action={
          <Link to="/events" className="btn btn--primary">
            {t("events.backToEvents")}
          </Link>
        }
      />
    );
  }
  if (!event) return <p role="status">{t("common.loading")}</p>;

  const gallery = safeUrl(event.gallery_url);
  const upcoming = event.status === "upcoming";

  return (
    <article className="event-detail">
      <Link to="/events" className="back-link">
        ← {t("events.backToEvents")}
      </Link>

      {event.image && <img className="event-detail__image" src={event.image} alt="" />}

      <p className="club-card__meta">
        <EventStatusBadge status={event.status} />
        {event.rating_count > 0 && event.average_rating != null && (
          <Stars average={event.average_rating} count={event.rating_count} />
        )}
      </p>
      <h1>{event.title}</h1>
      {club && (
        <p className="event-detail__club">
          <Link to={`/clubs/${club.id}`}>{club.name}</Link>
        </p>
      )}

      <dl className="facts">
        <div>
          <dt>{t("eventDetail.date")}</dt>
          <dd>{event.event_date}</dd>
        </div>
        <div>
          <dt>{t("eventDetail.time")}</dt>
          <dd>
            {shortTime(event.event_time)} ·{" "}
            {t("eventDetail.duration", { minutes: event.duration_minutes })}
          </dd>
        </div>
        <div>
          <dt>{t("eventDetail.location")}</dt>
          <dd>{event.location}</dd>
        </div>
        <div>
          <dt>{t("eventDetail.capacity")}</dt>
          <dd>{event.max_participants}</dd>
        </div>
      </dl>

      {message && (
        <p
          className={`alert alert--${message.kind}`}
          role={message.kind === "error" ? "alert" : "status"}
        >
          {message.text}
        </p>
      )}

      <div className="event-detail__actions">
        {!user ? (
          upcoming && (
            <Link to="/login" state={{ from: location.pathname }} className="btn btn--primary">
              {t("eventDetail.loginToRegister")}
            </Link>
          )
        ) : mine?.kind === "registered" ? (
          <>
            <StatusBadge status="registered" />
            {upcoming && (
              <button type="button" className="btn btn--ghost" onClick={cancel} disabled={busy}>
                {t("eventDetail.cancel")}
              </button>
            )}
            {event.status === "ongoing" && (
              <p className="field-hint">{t("eventDetail.checkInHint")}</p>
            )}
            {event.status === "past" && !mine.attended && (
              <p className="field-hint">{t("ratings.notAttended")}</p>
            )}
          </>
        ) : mine?.kind === "waiting" ? (
          <>
            <StatusBadge status="waiting" position={mine.position} />
            {upcoming && (
              <button
                type="button"
                className="btn btn--ghost"
                onClick={leaveWaitlist}
                disabled={busy}
              >
                {t("eventDetail.leaveWaitlist")}
              </button>
            )}
          </>
        ) : mine?.kind === "none" && upcoming ? (
          <div>
            <button type="button" className="btn btn--primary" onClick={register} disabled={busy}>
              {t("eventDetail.register")}
            </button>
            <p className="field-hint">{t("eventRegister.fullHint")}</p>
          </div>
        ) : null}
        {(user?.role === "club_manager" || user?.role === "admin") && (
          <Link to={`/club-admin/events/${eventId}/attendance`} className="btn btn--ghost">
            {t("attendance.manage")}
          </Link>
        )}
        {gallery && (
          <a className="btn btn--ghost" href={gallery} target="_blank" rel="noopener noreferrer">
            {t("eventDetail.gallery")}
            <span className="visually-hidden"> ({t("common.opensInNewTab")})</span>
          </a>
        )}
      </div>

      {event.status === "past" && (
        <EventRatings
          eventId={eventId}
          canRate={mine?.kind === "registered" && mine.attended}
          onRated={reload}
        />
      )}

      {event.description && (
        <section className="panel">
          <h2>{t("eventDetail.about")}</h2>
          <p className="club-detail__desc">{event.description}</p>
        </section>
      )}
    </article>
  );
}
