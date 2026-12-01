import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, unwrap, uploadImage, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { formatDate } from "../../utils/format";
import ClubAdminShell, { FlashMessage, useAction, type Club } from "./ClubAdminShell";

const PAGE_SIZE = 20;
type Ann = Schemas["AnnouncementOut"];
type Draft = { title: string; content: string; type: "club" | "core_team"; published: boolean };
const EMPTY: Draft = { title: "", content: "", type: "club", published: true };

/** Duyuru formu; tür yalnızca eklerken seçilir (backend düzenlemede türü değiştirmez). */
function AnnouncementForm({
  initial,
  label,
  submitText,
  isNew,
  onSave,
  onCancel,
}: {
  initial: Draft;
  label: string;
  submitText: string;
  isNew: boolean;
  onSave: (d: Draft, image: File | null) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [d, setD] = useState(initial);
  const [image, setImage] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSave(d, image);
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
        <span>{t("clubAdmin.announcements.title")}</span>
        <input
          required
          minLength={2}
          maxLength={200}
          value={d.title}
          onChange={(e) => setD({ ...d, title: e.target.value })}
        />
      </label>
      <label className="field">
        <span>{t("clubAdmin.announcements.content")}</span>
        <textarea
          required
          rows={5}
          maxLength={5000}
          value={d.content}
          onChange={(e) => setD({ ...d, content: e.target.value })}
        />
      </label>
      {isNew && (
        <label className="field">
          <span>{t("clubAdmin.announcements.type")}</span>
          <select value={d.type} onChange={(e) => setD({ ...d, type: e.target.value as Draft["type"] })}>
            <option value="club">{t("announcements.types.club")}</option>
            <option value="core_team">{t("announcements.types.core_team")}</option>
          </select>
        </label>
      )}
      <label className="field">
        <span>
          {t("clubAdmin.image")} <small>({t("common.optional")})</small>
        </span>
        <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setImage(e.target.files?.[0] ?? null)} />
      </label>
      <label className="checkbox">
        <input type="checkbox" checked={d.published} onChange={(e) => setD({ ...d, published: e.target.checked })} />
        {t("clubAdmin.announcements.publish")}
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

/** Kulüp duyuruları (M12, FR-25): taslak / yayın, düzenleme, görsel, silme. */
export default function ClubAnnouncementsPage() {
  const { t } = useTranslation();
  return (
    <ClubAdminShell title={t("pages.clubAdminAnnouncements")}>{(club) => <Announcements club={club} />}</ClubAdminShell>
  );
}

function Announcements({ club }: { club: Club }) {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const { busy, msg, setMsg, run } = useAction();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Schemas["AnnouncementPage"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setData(
        unwrap(await api.GET("/api/v1/announcements", { params: { query: { club_id: club.id, include_drafts: true, page, size: PAGE_SIZE } } })),
      );
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [club.id, page]);

  useEffect(() => {
    void load();
  }, [load]);

  async function finish(a: Ann, image: File | null, key: string) {
    try {
      if (image) await uploadImage("announcements", a.id, image);
      setMsg({ kind: "success", text: t(key, { title: a.title }) });
    } catch (err) {
      setMsg({ kind: "error", text: `${t(key, { title: a.title })} ${errorText(err)}` });
    }
    await load();
  }

  const create = async (d: Draft, image: File | null) => {
    const a = unwrap(
      await api.POST("/api/v1/announcements", {
        body: {
          title: d.title.trim(),
          content: d.content.trim(),
          announcement_type: d.type,
          club_id: club.id,
          is_published: d.published,
        },
      }),
    );
    setCreating(false);
    await finish(a, image, d.published ? "clubAdmin.announcements.published" : "clubAdmin.announcements.drafted");
  };

  const update = (id: number) => async (d: Draft, image: File | null) => {
    const a = unwrap(
      await api.PATCH("/api/v1/announcements/{ann_id}", {
        params: { path: { ann_id: id } },
        body: { title: d.title.trim(), content: d.content.trim(), is_published: d.published },
      }),
    );
    setEditing(null);
    await finish(a, image, "clubAdmin.announcements.updated");
  };

  const remove = (a: Ann) => {
    if (!window.confirm(t("clubAdmin.announcements.deleteConfirm", { title: a.title }))) return;
    void run(async () => {
      unwrap(await api.DELETE("/api/v1/announcements/{ann_id}", { params: { path: { ann_id: a.id } } }));
      if (data && data.items.length === 1 && page > 1) setPage(page - 1);
      else await load();
      return t("clubAdmin.announcements.deleted", { title: a.title });
    });
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <>
      <FlashMessage msg={msg} />
      {creating ? (
        <section className="panel">
          <h2>{t("clubAdmin.announcements.new")}</h2>
          <AnnouncementForm
            initial={EMPTY}
            isNew
            label={t("clubAdmin.announcements.new")}
            submitText={t("clubAdmin.announcements.save")}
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
            {t("clubAdmin.announcements.new")}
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
        <EmptyState title={t("clubAdmin.announcements.empty")} />
      ) : (
        <>
          <ul className="admin-list">
            {data.items.map((a) =>
              editing === a.id ? (
                <li key={a.id} className="admin-item">
                  <AnnouncementForm
                    initial={{
                      title: a.title,
                      content: a.content,
                      type: a.announcement_type === "core_team" ? "core_team" : "club",
                      published: a.is_published,
                    }}
                    isNew={false}
                    label={t("clubAdmin.announcements.editLabel", { title: a.title })}
                    submitText={t("profile.save")}
                    onSave={update(a.id)}
                    onCancel={() => setEditing(null)}
                  />
                </li>
              ) : (
                <li key={a.id} className="admin-item">
                  <div className="club-row">
                    <span className="admin-item__title">{a.title}</span>
                    <span className="club-card__meta">
                      <span className={`tag tag--${a.announcement_type}`}>
                        {t(`announcements.types.${a.announcement_type}`, a.announcement_type)}
                      </span>
                      {!a.is_published && <span className="badge badge--pending">{t("clubAdmin.announcements.draft")}</span>}
                      <time className="club-row__meta" dateTime={a.published_at}>
                        {formatDate(a.published_at, i18n.language)}
                      </time>
                    </span>
                    <p className="club-row__text">{a.content}</p>
                  </div>
                  <div className="admin-item__actions">
                    <button
                      type="button"
                      className="btn btn--ghost"
                      disabled={busy}
                      aria-label={t("clubAdmin.announcements.editLabel", { title: a.title })}
                      onClick={() => {
                        setMsg(null);
                        setCreating(false);
                        setEditing(a.id);
                      }}
                    >
                      {t("systemAdmin.students.edit")}
                    </button>
                    <button
                      type="button"
                      className="btn btn--danger"
                      disabled={busy}
                      aria-label={t("clubAdmin.announcements.deleteLabel", { title: a.title })}
                      onClick={() => remove(a)}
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
