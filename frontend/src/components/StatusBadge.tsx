import { useTranslation } from "react-i18next";

export type Status = "registered" | "waitlisted" | "full" | "ended" | "pending";

/** Kayıt/etkinlik durum rozeti (doküman Bölüm 14, ilke 3). */
export default function StatusBadge({ status, position }: { status: Status; position?: number }) {
  const { t } = useTranslation();
  return (
    <span className={`badge badge--${status}`}>{t(`status.${status}`, { position })}</span>
  );
}
