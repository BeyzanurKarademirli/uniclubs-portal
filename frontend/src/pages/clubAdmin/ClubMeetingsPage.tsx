import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import ClubAdminShell, { FlashMessage, useAction, type Club } from "./ClubAdminShell";

const PAGE_SIZE = 20;
type Meeting = Schemas["MeetingOut"];
type Draft = { title: string; meeting_date: string; content: string; is_public: boolean };
const EMPTY: Draft = { title: "", meeting_date: "", content: "", is_public: true };

function MeetingForm({
  initial,
  label,
  submitText,
  onSave,
  onCancel,
}: {
  initial: Draft;
  label: string;
  submitText: string;
  onSave: (d: Draft) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [d, setD] = useState(initial);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSave({ ...d, title: d.title.trim(), content: d.content.trim() });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="form admin-form club-admin__form" onSubmit={(e) => void submit(e)} aria-label={label}>
      {error && (
        <p className="alert alert--error" role="alert">
          {error}
        </p>
      )}
      <label className="field">
        <span>{t("clubAdmin.meetings.title")}</span>
        <input
          required
          minLength={2}
          maxLength={200}
          value={d.title}
          onChange={(e) => setD({ ...d, title: e.target.value })}
        />
      </label>
      <label className="field">
        <span>{t("clubAdmin.meetings.date")}</span>
        <input type="date" required value={d.meeting_date} onChange={(e) => setD({ ...d, meeting_date: e.target.value })} />
      </label>
      <label className="field">
        <span>{t("clubAdmin.meetings.content")}</span>
        <textarea rows={6} maxLength={10000} value={d.content} onChange={(e) => setD({ ...d, content: e.target.value })} />
      </label>
      <label className="checkbox">
        <input type="checkbox" checked={d.is_public} onChange={(e) => setD({ ...d, is_public: e.target.checked })} />
        {t("clubAdmin.meetings.public")}
      </label>
      <div className="admin-item__actions">
        <button type="submit" className="btn btn--primary" disabled={busy}>
          {submitText}
        </button>
        <button type="button" className="btn btn--ghost" onClick={onCancel}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

/** Toplantı özetleri (M17, FR-34/FR-35): ekleme, düzenleme, silme; herkese açık / yalnızca yönetim. */
export default function ClubMeetingsPage() {
  const { t } = useTranslation();
  return <ClubAdminShell title={t("pages.clubAdminMeetings")}>{(club) => <Meetings club={club} />}</ClubAdminShell>;
}

function Meetings({ club }: { club: Club }) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { busy, msg, setMsg, run } = useAction();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Schemas["Page_MeetingOut_"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setData(
        unwrap(
          await api.GET("/api/v1/clubs/{club_id}/meetings", {
            params: { path: { club_id: club.id }, query: { page, size: PAGE_SIZE } },
          }),
        ),
      );
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [club.id, page]);

  useEffect(() => {
    void load();
  }, [load]);

  const create = async (d: Draft) => {
    const m = unwrap(await api.POST("/api/v1/clubs/{club_id}/meetings", { params: { path: { club_id: club.id } }, body: d }));
    setCreating(false);
    setMsg({ kind: "success", text: t("clubAdmin.meetings.created", { title: m.title }) });
    await load();
  };

  const update = (id: number) => async (d: Draft) => {
    const m = unwrap(await api.PATCH("/api/v1/meetings/{meeting_id}", { params: { path: { meeting_id: id } }, body: d }));
    setEditing(null);
    setMsg({ kind: "success", text: t("clubAdmin.meetings.updated", { title: m.title }) });
    await load();
  };

  const remove = (m: Meeting) => {
    if (!window.confirm(t("clubAdmin.meetings.deleteConfirm", { title: m.title }))) return;
    void run(async () => {
      unwrap(await api.DELETE("/api/v1/meetings/{meeting_id}", { params: { path: { meeting_id: m.id } } }));
      if (data && data.items.length === 1 && page > 1) setPage(page - 1);
      else await load();
      return t("clubAdmin.meetings.deleted", { title: m.title });
    });
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <>
      <FlashMessage msg={msg} />
      {creating ? (
        <section className="panel">
          <h2>{t("clubAdmin.meetings.new")}</h2>
          <MeetingForm
            initial={EMPTY}
            label={t("clubAdmin.meetings.new")}
            submitText={t("clubAdmin.meetings.save")}
            onSave={create}
            onCancel={() => setCreating(false)}
          />
        </section>
      ) : (
        <div className="club-admin__toolbar">
          <button
            type="button"
            className="btn btn--primary"
            onClick={() => {
              setMsg(null);
              setEditing(null);
              setCreating(true);
            }}
          >
            {t("clubAdmin.meetings.new")}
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
        <EmptyState title={t("clubAdmin.meetings.empty")} />
      ) : (
        <>
          <ul className="admin-list">
            {data.items.map((m) =>
              editing === m.id ? (
                <li key={m.id} className="admin-item">
                  <MeetingForm
                    initial={{ title: m.title, meeting_date: m.meeting_date, content: m.content, is_public: m.is_public }}
                    label={t("clubAdmin.meetings.editLabel", { title: m.title })}
                    submitText={t("profile.save")}
                    onSave={update(m.id)}
                    onCancel={() => setEditing(null)}
                  />
                </li>
              ) : (
                <li key={m.id} className="admin-item">
                  <div className="club-row">
                    <span className="admin-item__title">{m.title}</span>
                    <span className="club-card__meta">
                      <time className="club-row__meta" dateTime={m.meeting_date}>
                        {m.meeting_date}
                      </time>
                      {!m.is_public && <span className="badge badge--ended">{t("clubAdmin.meetings.private")}</span>}
                    </span>
                    {m.content && <p className="club-row__text">{m.content}</p>}
                  </div>
                  <div className="admin-item__actions">
                    <button
                      type="button"
                      className="btn btn--ghost"
                      disabled={busy}
                      aria-label={t("clubAdmin.meetings.editLabel", { title: m.title })}
                      onClick={() => {
                        setMsg(null);
                        setCreating(false);
                        setEditing(m.id);
                      }}
                    >
                      {t("systemAdmin.students.edit")}
                    </button>
                    <button
                      type="button"
                      className="btn btn--danger"
                      disabled={busy}
                      aria-label={t("clubAdmin.meetings.deleteLabel", { title: m.title })}
                      onClick={() => remove(m)}
                    >
                      {t("systemAdmin.delete")}
                    </button>
                  </div>
                </li>
              ),
            )}
          </ul>
          <Pager page={page} totalPages={totalPages} onChange={setPage} />
        </>
      )}
    </>
  );
}
