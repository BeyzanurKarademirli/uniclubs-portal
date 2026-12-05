import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { formatDateTime, istanbulDayToUtc } from "../../utils/format";
import SystemAdminNav from "./SystemAdminNav";
import "../../styles/admin.css";
import "./SystemAdmin.css";

const PAGE_SIZE = 50;

/** Backend'in yazdığı işlemler (audit.log çağrıları). Bilinmeyen bir işlem ham adıyla gösterilir. */
const ACTIONS = [
  "club.create",
  "club.approve",
  "club.delete",
  "manager.assign",
  "manager.unassign",
  "event.approve",
  "event.reject",
  "event.delete",
  "attendance.open",
  "attendance.close",
  "attendance.manual",
  "attendance.auto_close",
  "core_team.approved",
  "core_team.rejected",
  "member.remove",
  "student.create",
  "student.update",
  "student.delete",
  "team.remove",
  "message.report",
  "message_report.review",
  "message_report.hide",
  "message_report.dismiss",
];
const TARGET_TYPES = ["club", "event", "student", "user", "project_team", "core_team_application", "message", "message_report"];

const isDate = (v: string | null) => (v && /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : "");

/**
 * Denetim kaydı (M24, FR-46): yönetici işlemleri; işlem, hedef türü, kişi ve tarih aralığı
 * filtreleri adres çubuğunda tutulur. Tarihler Türkiye günü olarak seçilir, backend'e UTC gider.
 */
export default function SystemAuditPage() {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();

  const action = params.get("action") ?? "";
  const targetType = params.get("target_type") ?? "";
  const actorId = Number(params.get("actor")) || 0;
  const actorEmail = params.get("actor_email") ?? "";
  const from = isDate(params.get("from"));
  const to = isDate(params.get("to"));
  const page = Math.max(1, Number(params.get("page")) || 1);

  const [data, setData] = useState<Schemas["AuditPage"] | null>(null);
  const [error, setError] = useState<unknown>(null);

  function update(changes: Record<string, string | null>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        if (!("page" in changes)) next.delete("page");
        return next;
      },
      { replace: true },
    );
  }

  useEffect(() => {
    let active = true;
    setError(null);
    api
      .GET("/api/v1/admin/audit-log", {
        params: {
          query: {
            action: action || undefined,
            target_type: targetType || undefined,
            actor_id: actorId || undefined,
            date_from: from ? istanbulDayToUtc(from, "start") : undefined,
            date_to: to ? istanbulDayToUtc(to, "end") : undefined,
            page,
            size: PAGE_SIZE,
          },
        },
      })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [action, targetType, actorId, from, to, page]);

  const actionLabel = (a: string) =>
    t(`systemAdmin.audit.actions.${a.replace(".", "_")}`, { defaultValue: a });
  const targetLabel = (tt: string) => t(`systemAdmin.audit.targets.${tt}`, { defaultValue: tt });

  const hasFilters = Boolean(action || targetType || actorId || from || to);
  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <h1>{t("pages.systemAdminAudit")}</h1>
      <SystemAdminNav />

      <form className="filter-bar audit-filters" onSubmit={(e) => e.preventDefault()}>
        <label className="field">
          <span>{t("systemAdmin.audit.action")}</span>
          <select value={action} onChange={(e) => update({ action: e.target.value || null })}>
            <option value="">{t("systemAdmin.audit.allActions")}</option>
            {ACTIONS.map((a) => (
              <option key={a} value={a}>
                {actionLabel(a)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{t("systemAdmin.audit.targetType")}</span>
          <select value={targetType} onChange={(e) => update({ target_type: e.target.value || null })}>
            <option value="">{t("systemAdmin.audit.allTargets")}</option>
            {TARGET_TYPES.map((tt) => (
              <option key={tt} value={tt}>
                {targetLabel(tt)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{t("systemAdmin.audit.from")}</span>
          <input type="date" value={from} max={to || undefined} onChange={(e) => update({ from: e.target.value || null })} />
        </label>
        <label className="field">
          <span>{t("systemAdmin.audit.to")}</span>
          <input type="date" value={to} min={from || undefined} onChange={(e) => update({ to: e.target.value || null })} />
        </label>
      </form>

      {hasFilters && (
        <div className="audit-active">
          {actorId > 0 && (
            <span className="tag">
              {t("systemAdmin.audit.byActor", { actor: actorEmail || `#${actorId}` })}
            </span>
          )}
          <button
              type="button"
              className="btn btn--ghost"
              onClick={() =>
                update({ action: null, target_type: null, actor: null, actor_email: null, from: null, to: null })
              }
            >
              {t("clubs.clearFilters")}
            </button>
        </div>
      )}

      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState title={hasFilters ? t("systemAdmin.audit.noResults") : t("systemAdmin.audit.empty")} />
      ) : (
        <>
          <p className="result-count" role="status">
            {t("systemAdmin.audit.count", { count: data.total })}
          </p>
          <ul className="admin-list">
            {data.items.map((a) => (
              <li key={a.id} className="admin-item admin-item--compact audit-row">
                <div className="audit-row__main">
                  <span className="admin-item__title">{actionLabel(a.action)}</span>
                  <span className="audit-row__target">
                    {targetLabel(a.target_type)}
                    {a.target_id != null && ` #${a.target_id}`}
                    {a.target_repr && `: ${a.target_repr}`}
                  </span>
                  <span className="audit-row__meta">
                    <time dateTime={a.created_at}>{formatDateTime(a.created_at, i18n.language)}</time>
                    {a.ip_address && ` · ${a.ip_address}`}
                  </span>
                </div>
                <div className="audit-row__actor">
                  {a.actor_id == null ? (
                    <span className="audit-row__meta">{t("systemAdmin.audit.deletedActor")}</span>
                  ) : a.actor_id === actorId ? (
                    <span className="audit-row__meta">{a.actor_email ?? `#${a.actor_id}`}</span>
                  ) : (
                    <button
                      type="button"
                      className="btn btn--ghost audit-row__actor-btn"
                      title={t("systemAdmin.audit.filterByActor")}
                      aria-label={t("systemAdmin.audit.filterByActorLabel", {
                        actor: a.actor_email ?? `#${a.actor_id}`,
                      })}
                      onClick={() =>
                        update({ actor: String(a.actor_id), actor_email: a.actor_email ?? null })
                      }
                    >
                      {a.actor_email ?? `#${a.actor_id}`}
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
          <Pager page={page} totalPages={totalPages} onChange={(p) => update({ page: p > 1 ? String(p) : null })} />
        </>
      )}
    </section>
  );
}
