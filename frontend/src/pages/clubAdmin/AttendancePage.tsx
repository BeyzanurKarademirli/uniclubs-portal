import QRCode from "qrcode";
import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../../api/client";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { useEvent } from "../../hooks/useEvent";
import { shortTime } from "../../utils/format";
import "./AttendancePage.css";

type Attendee = Schemas["AttendeeOut"];

const LIST_REFRESH_MS = 5000;
const PAGE_SIZE = 50;

/**
 * Kulüp yöneticisi yoklama ekranı (M09, FR-19/FR-20, ADR-006):
 * dönen QR (token backend'den, refresh_every saniyede bir yenilenir), canlı sayaç,
 * elle işaretleme, yoklamayı açma/kapatma (kapatınca sertifika üretilir).
 */
export default function AttendancePage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const eventId = Number(useParams().id);
  const { event, error: loadError } = useEvent(eventId);
  const path = { params: { path: { event_id: eventId } } };

  const [open, setOpen] = useState<boolean | null>(null);
  const [qr, setQr] = useState<string | null>(null);
  const [refreshEvery, setRefreshEvery] = useState(60);
  const [attendees, setAttendees] = useState<Attendee[]>([]);
  // Sayaç sayfadan bağımsızdır: backend toplam kayıtlı ve gelen sayısını döndürür (B8)
  const [counts, setCounts] = useState({ registered: 0, attended: 0, total: 0 });
  const [page, setPage] = useState(1);
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);

  // Token al, QR'a çevir. 409 attendance_closed => yoklama kapalı.
  const loadToken = useCallback(async () => {
    try {
      const r = unwrap(await api.GET("/api/v1/events/{event_id}/attendance/token", path)) as {
        token: string;
        refresh_every?: number;
      };
      const url = `${window.location.origin}/events/${eventId}/check-in?t=${encodeURIComponent(r.token)}`;
      setQr(await QRCode.toDataURL(url, { margin: 1, width: 320 }));
      if (r.refresh_every) setRefreshEvery(r.refresh_every);
      setOpen(true);
    } catch (e) {
      setQr(null);
      if (e instanceof ApiError && e.code === "attendance_closed") setOpen(false);
      else {
        setOpen(false);
        setMessage({ kind: "error", text: errorText(e) });
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventId]);

  const loadAttendees = useCallback(async () => {
    try {
      const r = unwrap(
        await api.GET("/api/v1/events/{event_id}/registrations", {
          params: {
            path: { event_id: eventId },
            query: { page, size: PAGE_SIZE, q: query || undefined },
          },
        }),
      );
      setAttendees(r.items);
      setCounts({ registered: r.registered_count, attended: r.attended_count, total: r.total });
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventId, page, query]);

  useEffect(() => {
    void loadToken();
  }, [loadToken]);

  useEffect(() => {
    void loadAttendees();
  }, [loadAttendees]);

  // QR yoklama açıkken düzenli yenilenir (token 2 dk geçerli, 60 sn'de bir döner)
  useEffect(() => {
    if (!open) return;
    const id = setInterval(() => void loadToken(), refreshEvery * 1000);
    return () => clearInterval(id);
  }, [open, refreshEvery, loadToken]);

  // Canlı sayaç: katılımcı listesi birkaç saniyede bir yenilenir
  useEffect(() => {
    if (!open) return;
    const id = setInterval(() => void loadAttendees(), LIST_REFRESH_MS);
    return () => clearInterval(id);
  }, [open, loadAttendees]);

  async function run(action: () => Promise<string | null>) {
    setBusy(true);
    setMessage(null);
    try {
      const text = await action();
      if (text) setMessage({ kind: "success", text });
    } catch (e) {
      setMessage({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  const openAttendance = () =>
    run(async () => {
      unwrap(await api.POST("/api/v1/events/{event_id}/attendance/open", path));
      await loadToken();
      return t("attendance.opened");
    });

  const closeAttendance = () => {
    if (!window.confirm(t("attendance.closeConfirm"))) return;
    void run(async () => {
      const r = unwrap(await api.POST("/api/v1/events/{event_id}/attendance/close", path)) as {
        certificates_issued?: number;
      };
      setOpen(false);
      setQr(null);
      await loadAttendees();
      return t("attendance.closed", { count: r.certificates_issued ?? 0 });
    });
  };

  // İyimser güncelleme: kutucuk hemen değişir, backend hata verirse geri alınır.
  async function mark(a: Attendee) {
    const next = !a.attended;
    const setOne = (value: boolean) =>
      setAttendees((list) =>
        list.map((x) => (x.student_id === a.student_id ? { ...x, attended: value } : x)),
      );
    setOne(next);
    setCounts((c) => ({ ...c, attended: c.attended + (next ? 1 : -1) }));
    setMessage(null);
    try {
      unwrap(
        await api.PATCH("/api/v1/events/{event_id}/attendance/{student_id}", {
          params: { path: { event_id: eventId, student_id: a.student_id } },
          body: { attended: next },
        }),
      );
    } catch (e) {
      setOne(a.attended);
      setCounts((c) => ({ ...c, attended: c.attended + (next ? -1 : 1) }));
      setMessage({ kind: "error", text: errorText(e) });
    }
  }

  if (loadError) return <p className="alert alert--error">{errorText(loadError)}</p>;
  if (!event) return <p role="status">{t("common.loading")}</p>;

  const totalPages = Math.max(1, Math.ceil(counts.total / PAGE_SIZE));

  return (
    <section className="attendance">
      <Link to={`/events/${eventId}`} className="back-link">
        ← {t("attendance.backToEvent")}
      </Link>
      <p className="action-card__eyebrow">{t("pages.clubAdminAttendance")}</p>
      <h1>{event.title}</h1>
      <p className="action-card__meta">
        {event.event_date} · {shortTime(event.event_time)} · {event.location}
      </p>

      <p className="attendance__counter" role="status" aria-live="polite">
        <span className="attendance__count">{counts.attended}</span>
        <span>/ {counts.registered}</span>
        <span className="attendance__count-label">{t("attendance.present")}</span>
      </p>

      {message && (
        <p
          className={`alert alert--${message.kind}`}
          role={message.kind === "error" ? "alert" : "status"}
        >
          {message.text}
        </p>
      )}

      {open === null ? (
        <p role="status">{t("common.loading")}</p>
      ) : open ? (
        <div className="attendance__qr-box">
          {qr && (
            <img
              className="attendance__qr"
              src={qr}
              alt={t("attendance.qrAlt")}
              width={320}
              height={320}
            />
          )}
          <p className="field-hint">{t("attendance.qrHint", { seconds: refreshEvery })}</p>
          <button type="button" className="btn btn--ghost" onClick={closeAttendance} disabled={busy}>
            {t("attendance.close")}
          </button>
        </div>
      ) : (
        <div>
          <p className="field-hint">{t("attendance.closedHint")}</p>
          <button type="button" className="btn btn--primary" onClick={openAttendance} disabled={busy}>
            {t("attendance.open")}
          </button>
        </div>
      )}

      <section className="panel">
        <h2>{t("attendance.listTitle")}</h2>
        <form
          className="filter-bar"
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            setPage(1);
            setQuery(q.trim());
          }}
        >
          <label className="field filter-bar__search">
            <span className="visually-hidden">{t("attendance.search")}</span>
            <input
              type="search"
              value={q}
              placeholder={t("attendance.search")}
              onChange={(e) => setQ(e.target.value)}
            />
          </label>
          <button type="submit" className="btn btn--ghost">
            {t("attendance.searchButton")}
          </button>
        </form>
        {attendees.length === 0 ? (
          <p className="field-hint">
            {query ? t("attendance.noMatches") : t("attendance.noRegistrations")}
          </p>
        ) : (
          <ul className="attendance__list">
            {attendees.map((a) => (
              <li key={a.student_id} className="attendance__row">
                <span>
                  <span className="attendance__name">{a.full_name}</span>
                  <span className="attendance__dept">{a.department}</span>
                </span>
                <label className="checkbox">
                  <input
                    type="checkbox"
                    checked={a.attended}
                    onChange={() => void mark(a)}
                  />
                  {t("attendance.markPresent")}
                </label>
              </li>
            ))}
          </ul>
        )}
        <Pager page={page} totalPages={totalPages} onChange={setPage} />
      </section>

      <section className="panel">
        <h2>{t("attendance.registrationQrTitle")}</h2>
        <p className="field-hint">{t("attendance.registrationQrText")}</p>
        <a
          className="btn btn--ghost"
          href={`/api/v1/events/${eventId}/qr.png`}
          download={`event-${eventId}-registration-qr.png`}
        >
          {t("attendance.downloadRegistrationQr")}
        </a>
      </section>
    </section>
  );
}
