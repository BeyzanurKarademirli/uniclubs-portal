import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { formatDateTime } from "../../utils/format";
import SystemAdminNav from "./SystemAdminNav";
import { useAllClubs } from "./useClubNames";
import "../../styles/admin.css";
import "./SystemAdmin.css";

type Report = Schemas["MessageReportOut"];
type Reviewed = Schemas["MessageReportReviewOut"];
const STATUSES = ["open", "hidden", "dismissed"] as const;
type Status = (typeof STATUSES)[number];
const PAGE_SIZE = 20;

/**
 * Mesaj şikâyetleri (M13.2, ADR-013). Listede mesaj içeriği yoktur; içerik yalnız "İncele"
 * düğmesiyle açılır (POST, audit log'a yazılır; sayfa açılışında otomatik çağrılmaz).
 */
export default function SystemReportsPage() {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const status = (STATUSES as readonly string[]).includes(params.get("status") ?? "") ? (params.get("status") as Status) : "open";
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Schemas["MessageReportPage"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [opened, setOpened] = useState<Record<number, Reviewed["message"]>>({});
  const [busy, setBusy] = useState<number | null>(null);
  const [msg, setMsg] = useState<{ kind: "error" | "success"; text: string } | null>(null);
  const { names } = useAllClubs();

  const load = useCallback(async () => {
    try {
      setData(unwrap(await api.GET("/api/v1/admin/message-reports", { params: { query: { status, page, size: PAGE_SIZE } } })));
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [status, page]);
  useEffect(() => {
    void load();
  }, [load]);

  const review = async (r: Report) => {
    setBusy(r.id);
    setMsg(null);
    try {
      const out = unwrap(
        await api.POST("/api/v1/admin/message-reports/{report_id}/review", { params: { path: { report_id: r.id } } }),
      );
      setOpened((o) => ({ ...o, [r.id]: out.message }));
    } catch (e) {
      setMsg({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  const resolve = async (r: Report, action: "hide" | "dismiss") => {
    if (action === "hide" && !window.confirm(t("reports.hideConfirm"))) return;
    setBusy(r.id);
    setMsg(null);
    try {
      unwrap(
        await api.POST("/api/v1/admin/message-reports/{report_id}/resolve", {
          params: { path: { report_id: r.id } },
          body: { action },
        }),
      );
      setMsg({ kind: "success", text: action === "hide" ? t("reports.hidden") : t("reports.dismissed") });
      await load();
    } catch (e) {
      setMsg({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(null);
    }
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <h1>{t("pages.systemAdminReports")}</h1>
      <SystemAdminNav />
      <p className="page-intro">{t("reports.intro")}</p>

      <div className="tabs" role="tablist" aria-label={t("reports.filter")}>
        {STATUSES.map((s) => (
          <button
            key={s}
            type="button"
            role="tab"
            aria-selected={status === s}
            className={`tabs__tab${status === s ? " tabs__tab--active" : ""}`}
            onClick={() => {
              setPage(1);
              setOpened({});
              setMsg(null);
              setParams(s === "open" ? {} : { status: s }, { replace: true });
            }}
          >
            {t(`reports.status.${s}`)}
          </button>
        ))}
      </div>

      {msg && (
        <p className={`alert alert--${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          {msg.text}
        </p>
      )}

      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState title={t(`reports.empty.${status}`)} />
      ) : (
        <>
          <ul className="admin-list">
            {data.items.map((r) => {
              const m = opened[r.id];
              return (
                <li key={r.id} className="admin-item report">
                  <div className="report__head">
                    <span className="admin-item__title">{t("reports.reportNo", { id: r.id })}</span>
                    <span className="club-row__meta">
                      {t("reports.reportedAt", { date: formatDateTime(r.created_at, i18n.language) })}
                      {r.resolved_at && <> · {t("reports.resolvedAt", { date: formatDateTime(r.resolved_at, i18n.language) })}</>}
                    </span>
                    <p className="report__reason">
                      <strong>{t("reports.reason")}:</strong> {r.reason || t("reports.noReason")}
                    </p>
                  </div>
                  {m ? (
                    <div className="report__message">
                      <p className="club-row__meta">
                        {t("reports.messageMeta", {
                          name: m.sender_name,
                          club: names[m.receiver_club_id] ?? `#${m.receiver_club_id}`,
                          date: formatDateTime(m.sent_at, i18n.language),
                        })}
                      </p>
                      <blockquote>{m.is_hidden ? <em>{t("messages.hidden")}</em> : m.content}</blockquote>
                    </div>
                  ) : (
                    <p className="field-hint">{t("reports.auditHint")}</p>
                  )}
                  <div className="admin-item__actions">
                    {!m && (
                      <button type="button" className="btn btn--ghost" disabled={busy === r.id} onClick={() => void review(r)}>
                        {t("reports.review")}
                      </button>
                    )}
                    {r.status === "open" && (
                      <>
                        <button
                          type="button"
                          className="btn btn--danger"
                          disabled={busy === r.id}
                          onClick={() => void resolve(r, "hide")}
                        >
                          {t("reports.hide")}
                        </button>
                        <button
                          type="button"
                          className="btn btn--ghost"
                          disabled={busy === r.id}
                          onClick={() => void resolve(r, "dismiss")}
                        >
                          {t("reports.dismiss")}
                        </button>
                      </>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
          <Pager page={page} totalPages={totalPages} onChange={setPage} />
        </>
      )}
    </section>
  );
}
