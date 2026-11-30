import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap } from "../../api/client";
import { useApiError } from "../../hooks/useApiError";
import { shortTime } from "../../utils/format";
import type { Pending } from "./pending";

/** Onay bekleyen etkinlikler: onayla / gerekçeyle reddet (M24). */
export default function PendingEvents({
  events,
  clubNames,
  onChange,
}: {
  events: Pending["events"];
  clubNames: Record<number, string>;
  onChange: () => Promise<void>;
}) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [rejecting, setRejecting] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState<{ kind: "error" | "success"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMsg(null);
    try {
      const text = await action();
      await onChange();
      setMsg({ kind: "success", text });
    } catch (e) {
      setMsg({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  const approve = (id: number, title: string) =>
    run(async () => {
      unwrap(await api.POST("/api/v1/events/{event_id}/approve", { params: { path: { event_id: id } } }));
      return t("systemAdmin.eventApproved", { title });
    });

  const reject = (id: number, title: string) =>
    run(async () => {
      unwrap(
        await api.POST("/api/v1/events/{event_id}/reject", {
          params: { path: { event_id: id } },
          body: { reason: reason.trim() },
        }),
      );
      setRejecting(null);
      setReason("");
      return t("systemAdmin.eventRejected", { title });
    });

  return (
    <>
      {msg && (
        <p className={`alert alert--${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          {msg.text}
        </p>
      )}
      {events.length === 0 ? (
        <p className="field-hint">{t("systemAdmin.noPendingEvents")}</p>
      ) : (
        <ul className="admin-list">
          {events.map((e) => (
            <li key={e.id} className="admin-item">
              <div>
                <Link to={`/events/${e.id}`} className="admin-item__title">
                  {e.title}
                </Link>
                <p className="field-hint">
                  {e.club_name ?? clubNames[e.club_id] ?? `#${e.club_id}`} · {e.event_date} · {shortTime(e.event_time)}
                </p>
              </div>
              {rejecting === e.id ? (
                <form
                  className="form admin-item__reject"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    void reject(e.id, e.title);
                  }}
                >
                  <label className="field">
                    <span>{t("systemAdmin.rejectReason")}</span>
                    <textarea
                      rows={2}
                      maxLength={500}
                      value={reason}
                      onChange={(ev) => setReason(ev.target.value)}
                    />
                  </label>
                  <div className="admin-item__actions">
                    <button type="submit" className="btn btn--danger" disabled={busy}>
                      {t("systemAdmin.confirmReject")}
                    </button>
                    <button
                      type="button"
                      className="btn btn--ghost"
                      onClick={() => setRejecting(null)}
                    >
                      {t("common.cancel")}
                    </button>
                  </div>
                </form>
              ) : (
                <div className="admin-item__actions">
                  <button
                    type="button"
                    className="btn btn--primary"
                    disabled={busy}
                    onClick={() => void approve(e.id, e.title)}
                  >
                    {t("systemAdmin.approve")}
                  </button>
                  <button
                    type="button"
                    className="btn btn--ghost"
                    disabled={busy}
                    onClick={() => {
                      setRejecting(e.id);
                      setReason("");
                    }}
                  >
                    {t("systemAdmin.reject")}
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
