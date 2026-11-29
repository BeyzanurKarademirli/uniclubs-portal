import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";
import { api, ApiError, unwrap } from "../api/client";
import StatusBadge from "../components/StatusBadge";
import { useApiError } from "../hooks/useApiError";
import { useEvent } from "../hooks/useEvent";

type Result = { kind: "registered" } | { kind: "waiting"; position: number };

/** Etkinlik kayıt QR'ının açtığı sayfa: tek düğmeyle kayıt, dolu ise bekleme listesi (M07, M08). */
export default function EventRegisterPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const eventId = Number(useParams().id);
  const { event, error: loadError } = useEvent(eventId);
  const [result, setResult] = useState<Result | null>(null);
  const [full, setFull] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const path = { params: { path: { event_id: eventId } } };

  async function run(action: () => Promise<void>) {
    setError(null);
    setBusy(true);
    try {
      await action();
    } catch (e) {
      // QR ikinci kez okutulduysa hata yerine mevcut durumu göster
      if (e instanceof ApiError && e.code === "already_registered") {
        setResult({ kind: "registered" });
      } else if (e instanceof ApiError && e.code === "already_waiting") {
        const w = unwrap(await api.GET("/api/v1/events/{event_id}/waitlist/me", path));
        setResult({ kind: "waiting", position: w.position ?? 0 });
      } else if (e instanceof ApiError && e.code === "event_full") {
        setFull(true);
      } else {
        setError(errorText(e));
      }
    } finally {
      setBusy(false);
    }
  }

  const register = () =>
    run(async () => {
      unwrap(await api.POST("/api/v1/events/{event_id}/registrations", path));
      setResult({ kind: "registered" });
    });

  const joinWaitlist = () =>
    run(async () => {
      const w = unwrap(await api.POST("/api/v1/events/{event_id}/waitlist", path));
      setResult({ kind: "waiting", position: w.position ?? 0 });
    });

  if (loadError) return <p className="alert alert--error">{errorText(loadError)}</p>;
  if (!event) return <p role="status">{t("common.loading")}</p>;

  return (
    <section className="action-card">
      <p className="action-card__eyebrow">{t("eventRegister.eyebrow")}</p>
      <h1>{event.title}</h1>
      <p className="action-card__meta">
        {event.event_date} · {event.event_time.slice(0, 5)} · {event.location}
      </p>

      {error && (
        <p className="alert alert--error" role="alert">
          {error}
        </p>
      )}

      {result ? (
        <div className="action-card__result" role="status">
          {result.kind === "registered" ? (
            <StatusBadge status="registered" />
          ) : (
            <StatusBadge status="waiting" position={result.position} />
          )}
          <Link to={`/events/${eventId}`}>{t("eventRegister.viewEvent")}</Link>
        </div>
      ) : full ? (
        <>
          <p>{t("eventRegister.fullText")}</p>
          <button className="btn btn--primary btn--block" onClick={joinWaitlist} disabled={busy}>
            {t("eventRegister.joinWaitlist")}
          </button>
        </>
      ) : (
        <button className="btn btn--primary btn--block" onClick={register} disabled={busy}>
          {t("eventRegister.register")}
        </button>
      )}
    </section>
  );
}
