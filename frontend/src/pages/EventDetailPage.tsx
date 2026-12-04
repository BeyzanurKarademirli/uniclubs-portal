import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useParams } from "react-router";
import { api, ApiError, unwrap } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import EmptyState from "../components/EmptyState";
import EventRatings from "../components/EventRatings";
import EventStatusBadge from "../components/EventStatusBadge";
import Stars from "../components/Stars";
import StatusBadge from "../components/StatusBadge";
import { useApiError } from "../hooks/useApiError";
import { useEvent } from "../hooks/useEvent";
import { googleCalendarUrl, safeUrl, shortTime } from "../utils/format";

/** Öğrencinin bu etkinlikteki durumu. null = giriş yapılmamış. */
type MyStatus =
  | { kind: "none" }
  | { kind: "registered"; attended: boolean }
  | { kind: "waiting"; position: number | null };

/**
 * Etkinlik detayı (M06-M09, M18, M19): kayıt, iptal, bekleme listesi, kayıt QR'ı.
 * Görüntüleyenin durumu ve doluluk etkinlik yanıtında gelir (ek istek yok).
 * Her sayfada tek birincil eylem (Bölüm 14, ilke 2).
 */
export default function EventDetailPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const location = useLocation();
  const eventId = Number(useParams().id);
  const { event, error: loadError, reload } = useEvent(eventId);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);

  const path = { params: { path: { event_id: eventId } } };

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
    await reload();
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
  const mine: MyStatus | null = !user
    ? null
    : event.my_status === "registered"
      ? { kind: "registered", attended: event.my_attended ?? false }
      : event.my_status === "waiting"
        ? { kind: "waiting", position: event.my_position ?? null }
        : { kind: "none" };
  const full = event.registered_count >= event.max_participants;
  // Yoklama ekranı yalnızca bu etkinliğin kulübünün yöneticisine (kulüp paneli rotası)
  const managesThis = user?.role === "club_manager" && user.managed_club_id === event.club_id;

  return (
    <article className="event-detail">
      <Link to="/events" className="back-link">
        ← {t("events.backToEvents")}
      </Link>

      {event.image && <img className="event-detail__image" src={event.image} alt="" />}

      <p className="club-card__meta">
        <EventStatusBadge status={event.status} />
        {!event.is_approved && <StatusBadge status="pending" />}
        {upcoming && full && mine?.kind !== "registered" && <StatusBadge status="full" />}
        {event.rating_count > 0 && event.average_rating != null && (
          <Stars average={event.average_rating} count={event.rating_count} />
        )}
      </p>
      <h1>{event.title}</h1>
      {event.club_name && (
        <p className="event-detail__club">
          <Link to={`/clubs/${event.club_id}`}>{event.club_name}</Link>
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
          <dd>
            {t("eventDetail.seats", {
              registered: event.registered_count,
              max: event.max_participants,
            })}
          </dd>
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
            {mine.position != null ? (
              <StatusBadge status="waiting" position={mine.position} />
            ) : (
              <span className="badge badge--waiting">{t("eventDetail.onWaitlist")}</span>
            )}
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
              {full ? t("eventDetail.joinWaitlist") : t("eventDetail.register")}
            </button>
            <p className="field-hint">{t("eventRegister.fullHint")}</p>
          </div>
        ) : null}
        {managesThis && event.is_approved && (
          <Link to={`/club-admin/events/${eventId}/attendance`} className="btn btn--ghost">
            {t("attendance.manage")}
          </Link>
        )}
        {upcoming && event.is_approved && (
          <a
            className="btn btn--ghost"
            href={`/api/v1/events/${eventId}/qr.png`}
            download={`event-${eventId}-qr.png`}
          >
            {t("eventDetail.downloadQr")}
          </a>
        )}
        {event.status !== "past" && (
          <a
            className="btn btn--ghost"
            href={googleCalendarUrl({ ...event, url: window.location.href })}
            target="_blank"
            rel="noopener noreferrer"
          >
            {t("eventDetail.addToGoogleCalendar")}
            <span className="visually-hidden"> ({t("common.opensInNewTab")})</span>
          </a>
        )}
        {event.is_approved && event.status !== "past" && (
          <a className="btn btn--ghost" href={`/api/v1/events/${eventId}/calendar.ics`} download={`event-${eventId}.ics`}>
            {t("eventDetail.downloadIcs")}
          </a>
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
