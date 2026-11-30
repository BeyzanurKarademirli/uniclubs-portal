import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { formatDate } from "../../utils/format";
import ClubAdminShell, { FlashMessage, useAction, type Club } from "./ClubAdminShell";

const PAGE_SIZE = 20;

/** Üyeler (M04, FR-10) ve çekirdek ekip başvuruları (M05, FR-11). */
export default function ClubMembersPage() {
  const { t } = useTranslation();
  return <ClubAdminShell title={t("pages.clubAdminMembers")}>{(club) => <Members club={club} />}</ClubAdminShell>;
}

function Members({ club }: { club: Club }) {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const { busy, msg, run } = useAction();
  const [apps, setApps] = useState<Schemas["CoreApplicationOut"][] | null>(null);
  const [members, setMembers] = useState<Schemas["Page_MemberOut_"] | null>(null);
  const [page, setPage] = useState(1);
  const [error, setError] = useState<unknown>(null);
  const path = { club_id: club.id };

  const loadApps = useCallback(async () => {
    const r = await api.GET("/api/v1/clubs/{club_id}/core-team/applications", {
      params: { path: { club_id: club.id }, query: { size: 100 } },
    });
    setApps(unwrap(r).items);
  }, [club.id]);

  const loadMembers = useCallback(async () => {
    const r = await api.GET("/api/v1/clubs/{club_id}/members", {
      params: { path: { club_id: club.id }, query: { page, size: PAGE_SIZE } },
    });
    setMembers(unwrap(r));
  }, [club.id, page]);

  useEffect(() => {
    loadApps().catch(setError);
  }, [loadApps]);
  useEffect(() => {
    loadMembers().catch(setError);
  }, [loadMembers]);

  const decide = (a: Schemas["CoreApplicationOut"], approve: boolean) =>
    run(async () => {
      const p = { params: { path: { app_id: a.id } } };
      unwrap(
        approve
          ? await api.POST("/api/v1/core-team/{app_id}/approve", p)
          : await api.POST("/api/v1/core-team/{app_id}/reject", p),
      );
      await loadApps();
      const name = a.student_name || `#${a.student_id}`;
      return approve
        ? t("clubAdmin.members.approved", { name, unit: a.department })
        : t("clubAdmin.members.rejected", { name, unit: a.department });
    });

  const remove = (m: Schemas["MemberOut"]) => {
    if (!window.confirm(t("clubAdmin.members.removeConfirm", { name: m.full_name }))) return;
    void run(async () => {
      unwrap(
        await api.DELETE("/api/v1/clubs/{club_id}/members/{student_id}", {
          params: { path: { ...path, student_id: m.student_id } },
        }),
      );
      if (members && members.items.length === 1 && page > 1) setPage(page - 1);
      else await loadMembers();
      return t("clubAdmin.members.removed", { name: m.full_name });
    });
  };

  const pending = (apps ?? []).filter((a) => a.status === "pending");
  const decided = (apps ?? []).filter((a) => a.status !== "pending");
  const totalPages = members ? Math.max(1, Math.ceil(members.total / PAGE_SIZE)) : 1;

  if (error)
    return (
      <p className="alert alert--error" role="alert">
        {errorText(error)}
      </p>
    );

  return (
    <>
      <FlashMessage msg={msg} />

      <section className="panel">
        <h2>{t("clubAdmin.members.applications")}</h2>
        {!apps ? (
          <p role="status">{t("common.loading")}</p>
        ) : pending.length === 0 ? (
          <p className="field-hint">{t("clubAdmin.members.noApplications")}</p>
        ) : (
          <ul className="admin-list">
            {pending.map((a) => (
              <li key={a.id} className="admin-item">
                <div className="club-row">
                  <span className="admin-item__title">{a.student_name || `#${a.student_id}`}</span>
                  <span className="club-row__meta">
                    {t("clubAdmin.members.appliedFor", { unit: a.department })}
                    {a.student_department && ` · ${a.student_department}`}
                    {a.applied_at && ` · ${formatDate(a.applied_at, i18n.language)}`}
                  </span>
                </div>
                <div className="admin-item__actions">
                  <button
                    type="button"
                    className="btn btn--primary"
                    disabled={busy}
                    aria-label={t("clubAdmin.members.approveLabel", { name: a.student_name })}
                    onClick={() => void decide(a, true)}
                  >
                    {t("systemAdmin.approve")}
                  </button>
                  <button
                    type="button"
                    className="btn btn--ghost"
                    disabled={busy}
                    aria-label={t("clubAdmin.members.rejectLabel", { name: a.student_name })}
                    onClick={() => void decide(a, false)}
                  >
                    {t("systemAdmin.reject")}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {decided.length > 0 && (
          <details className="club-admin__history">
            <summary>{t("clubAdmin.members.decided", { count: decided.length })}</summary>
            <ul className="admin-list">
              {decided.map((a) => (
                <li key={a.id} className="admin-item admin-item--compact">
                  <span>
                    {a.student_name || `#${a.student_id}`} · {a.department}
                  </span>
                  <span className={`badge ${a.status === "approved" ? "badge--registered" : "badge--ended"}`}>
                    {t(`clubAdmin.members.status.${a.status}`, a.status)}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      <section className="panel">
        <h2>
          {t("clubAdmin.members.title")}
          {members && <span className="club-admin__count"> ({members.total})</span>}
        </h2>
        {!members ? (
          <p role="status">{t("common.loading")}</p>
        ) : members.items.length === 0 ? (
          <EmptyState title={t("clubAdmin.members.empty")} />
        ) : (
          <>
            <ul className="admin-list">
              {members.items.map((m) => (
                <li key={m.student_id} className="admin-item admin-item--compact">
                  <div className="club-row">
                    <span className="admin-item__title">{m.full_name}</span>
                    <span className="club-row__meta">{m.department}</span>
                  </div>
                  <button
                    type="button"
                    className="btn btn--danger"
                    disabled={busy}
                    aria-label={t("clubAdmin.members.removeLabel", { name: m.full_name })}
                    onClick={() => remove(m)}
                  >
                    {t("clubAdmin.members.remove")}
                  </button>
                </li>
              ))}
            </ul>
            <Pager page={page} totalPages={totalPages} onChange={setPage} />
          </>
        )}
      </section>
    </>
  );
}
