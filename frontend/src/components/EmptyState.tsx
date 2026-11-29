import type { ReactNode } from "react";

/** Boş ve hata durumları için ortak bileşen (doküman Bölüm 14, ilke 4). */
export default function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty-state" role="status">
      <p className="empty-state__title">{title}</p>
      {description && <p className="empty-state__text">{description}</p>}
      {action}
    </div>
  );
}
