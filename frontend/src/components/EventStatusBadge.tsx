import { useTranslation } from "react-i18next";

/** Etkinliğin zaman durumu: upcoming | ongoing | past (backend saate göre hesaplar). */
export default function EventStatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  if (status === "ongoing")
    return <span className="badge badge--registered">{t("events.status.ongoing")}</span>;
  if (status === "past") return <span className="badge badge--ended">{t("events.status.past")}</span>;
  return <span className="badge badge--upcoming">{t("events.status.upcoming")}</span>;
}
