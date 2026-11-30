import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap } from "../api/client";
import "./NotificationBell.css";

const POLL_MS = 60_000;
/** Bildirim sayfası okundu bilgisini değiştirince bu olayı yayar; zil sayıyı hemen yeniler. */
export const NOTIFICATIONS_CHANGED = "uniclubs:notifications-changed";

/** Üst menüdeki zil (M20): okunmamış bildirim sayısı, dakikada bir yenilenir. */
export default function NotificationBell() {
  const { t } = useTranslation();
  const [unread, setUnread] = useState(0);

  const load = useCallback(async () => {
    try {
      const r = unwrap(
        await api.GET("/api/v1/notifications", { params: { query: { unread_only: true, size: 1 } } }),
      );
      setUnread(r.unread);
    } catch {
      // Zil sessizce başarısız olabilir; sayfanın geri kalanını etkilemez
    }
  }, []);

  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), POLL_MS);
    const onChange = () => void load();
    window.addEventListener(NOTIFICATIONS_CHANGED, onChange);
    return () => {
      clearInterval(id);
      window.removeEventListener(NOTIFICATIONS_CHANGED, onChange);
    };
  }, [load]);

  const label =
    unread > 0 ? t("notifications.bellUnread", { count: unread }) : t("notifications.bell");
  return (
    <Link to="/notifications" className="bell" aria-label={label} title={label}>
      <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">
        <path
          fill="currentColor"
          d="M12 22a2.5 2.5 0 0 0 2.45-2h-4.9A2.5 2.5 0 0 0 12 22Zm7-6V11a7 7 0 0 0-5.5-6.84V3.5a1.5 1.5 0 0 0-3 0v.66A7 7 0 0 0 5 11v5l-2 2v1h18v-1l-2-2Z"
        />
      </svg>
      {unread > 0 && (
        <span className="bell__count" aria-hidden="true">
          {unread > 99 ? "99+" : unread}
        </span>
      )}
    </Link>
  );
}
