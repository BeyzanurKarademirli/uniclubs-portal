import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import EmptyState from "../components/EmptyState";
import { NOTIFICATIONS_CHANGED } from "../components/NotificationBell";
import Pager from "../components/Pager";
import { useApiError } from "../hooks/useApiError";
import { formatDateTime } from "../utils/format";
import "./NotificationsPage.css";

const PAGE_SIZE = 20;
type Notif = Schemas["NotifOut"];
type NotifPage = Schemas["NotifPage"];

const changed = () => window.dispatchEvent(new Event(NOTIFICATIONS_CHANGED));

/** Yalnızca uygulama içi göreli adreslere gidilir (açık yönlendirmeye karşı). */
function internalPath(url: string): string | null {
  return url.startsWith("/") && !url.startsWith("//") ? url : null;
}

/** Bildirimler (M20): liste, okundu işaretleme, tümünü okundu yap, e-posta ayarı. */
export default function NotificationsPage() {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const unreadOnly = params.get("filter") === "unread";
  const page = Math.max(1, Number(params.get("page")) || 1);

  const [data, setData] = useState<NotifPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [emailEnabled, setEmailEnabled] = useState<boolean | null>(null);
  const [savingPrefs, setSavingPrefs] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(
        unwrap(
          await api.GET("/api/v1/notifications", {
            params: { query: { unread_only: unreadOnly || undefined, page, size: PAGE_SIZE } },
          }),
        ),
      );
    } catch (e) {
      setError(errorText(e));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unreadOnly, page]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    api
      .GET("/api/v1/notifications/settings")
      .then(unwrap)
      .then((p) => setEmailEnabled(p.email_enabled))
      .catch(() => setEmailEnabled(null));
  }, []);

  async function open(n: Notif) {
    if (!n.is_read) {
      try {
        unwrap(
          await api.PATCH("/api/v1/notifications/{notif_id}/read", {
            params: { path: { notif_id: n.id } },
          }),
        );
        changed();
      } catch {
        // okundu işareti başarısız olsa da bağlantıya gidilir
      }
    }
    const to = internalPath(n.url);
    if (to) navigate(to);
    else void load();
  }

  async function markAll() {
    try {
      unwrap(await api.POST("/api/v1/notifications/read-all"));
      changed();
      await load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function toggleEmail(value: boolean) {
    setSavingPrefs(true);
    try {
      const p = unwrap(
        await api.PUT("/api/v1/notifications/settings", { body: { email_enabled: value } }),
      );
      setEmailEnabled(p.email_enabled);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSavingPrefs(false);
    }
  }

  const setFilter = (unread: boolean) =>
    setParams(unread ? { filter: "unread" } : {}, { replace: true });

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section className="notifications">
      <div className="page-heading">
        <h1>{t("pages.notifications")}</h1>
        {data && data.unread > 0 && (
          <button type="button" className="btn btn--ghost" onClick={() => void markAll()}>
            {t("notifications.markAll")}
          </button>
        )}
      </div>

      <div className="tabs" role="tablist" aria-label={t("notifications.filter")}>
        <button
          type="button"
          role="tab"
          aria-selected={!unreadOnly}
          className={`tabs__tab${!unreadOnly ? " tabs__tab--active" : ""}`}
          onClick={() => setFilter(false)}
        >
          {t("notifications.all")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={unreadOnly}
          className={`tabs__tab${unreadOnly ? " tabs__tab--active" : ""}`}
          onClick={() => setFilter(true)}
        >
          {t("notifications.unread", { count: data?.unread ?? 0 })}
        </button>
      </div>

      {error && (
        <p className="alert alert--error" role="alert">
          {error}
        </p>
      )}

      {!data ? (
        !error && <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState title={unreadOnly ? t("notifications.noUnread") : t("notifications.empty")} />
      ) : (
        <>
          <ul className="notif-list">
            {data.items.map((n) => (
              <li key={n.id}>
                <button
                  type="button"
                  className={`notif${n.is_read ? "" : " notif--unread"}`}
                  onClick={() => void open(n)}
                >
                  {!n.is_read && (
                    <span className="visually-hidden">{t("notifications.unreadLabel")}: </span>
                  )}
                  <span className="notif__title">{n.title}</span>
                  {n.body && <span className="notif__body">{n.body}</span>}
                  <time className="notif__date" dateTime={n.created_at}>
                    {formatDateTime(n.created_at, i18n.language)}
                  </time>
                </button>
              </li>
            ))}
          </ul>
          <Pager
            page={page}
            totalPages={totalPages}
            onChange={(n) =>
              setParams(
                { ...(unreadOnly ? { filter: "unread" } : {}), page: String(n) },
                { replace: true },
              )
            }
          />
        </>
      )}

      {emailEnabled !== null && (
        <section className="panel">
          <h2>{t("notifications.settings")}</h2>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={emailEnabled}
              disabled={savingPrefs}
              onChange={(e) => void toggleEmail(e.target.checked)}
            />
            {t("notifications.emailEnabled")}
          </label>
          <p className="field-hint">{t("notifications.emailHint")}</p>
        </section>
      )}
    </section>
  );
}
