import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams, useSearchParams } from "react-router";
import { api, unwrap } from "../api/client";
import { useApiError } from "../hooks/useApiError";
import { useEvent } from "../hooks/useEvent";

/** Yoklama QR'ının açtığı sayfa: /events/:id/check-in?t=<token>, tek düğmeli onay (M09). */
export default function CheckInPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const eventId = Number(useParams().id);
  const token = useSearchParams()[0].get("t");
  const { event, error: loadError } = useEvent(eventId);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function confirm() {
    if (!token) return;
    setError(null);
    setBusy(true);
    try {
      unwrap(
        await api.POST("/api/v1/events/{event_id}/check-in", {
          params: { path: { event_id: eventId } },
          body: { token },
        }),
      );
      setDone(true);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  if (loadError) return <p className="alert alert--error">{errorText(loadError)}</p>;
  if (!event) return <p role="status">{t("common.loading")}</p>;

  return (
    <section className="action-card">
      <p className="action-card__eyebrow">{t("pages.checkIn")}</p>
      <h1>{event.title}</h1>
      {!token ? (
        <p className="alert alert--error" role="alert">
          {t("checkIn.missingToken")}
        </p>
      ) : done ? (
        <p className="alert alert--success" role="status">
          {t("checkIn.done")}
        </p>
      ) : (
        <>
          {error && (
            <p className="alert alert--error" role="alert">
              {error}
            </p>
          )}
          <button className="btn btn--primary btn--block" onClick={confirm} disabled={busy}>
            {t("checkIn.confirm")}
          </button>
        </>
      )}
    </section>
  );
}
