import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, ApiError, unwrap, uploadImage, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import EventStatusBadge from "../../components/EventStatusBadge";
import StatusBadge from "../../components/StatusBadge";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { shortTime } from "../../utils/format";
import ClubAdminShell, { FlashMessage, useAction, type Club } from "./ClubAdminShell";

const PAGE_SIZE = 20;
const STATUSES = ["", "upcoming", "ongoing", "past"] as const;

type Event = Schemas["EventOut"];
type Draft = {
  title: string;
  description: string;
  location: string;
  event_date: string;
  event_time: string;
  duration_minutes: string;
  max_participants: string;
  gallery_url: string;
};

const EMPTY: Draft = {
  title: "",
  description: "",
  location: "",
  event_date: "",
  event_time: "",
  duration_minutes: "120",
  max_participants: "50",
  gallery_url: "",
};

function toDraft(e: Event): Draft {
  return {
    title: e.title,
    description: e.description,
    location: e.location,
    event_date: e.event_date,
    event_time: shortTime(e.event_time),
    duration_minutes: String(e.duration_minutes),
    max_participants: String(e.max_participants),
    gallery_url: e.gallery_url ?? "",
  };
}

function toBody(d: Draft) {
  return {
    title: d.title.trim(),
    description: d.description.trim(),
    location: d.location.trim(),
    event_date: d.event_date,
    event_time: d.event_time,
    duration_minutes: Number(d.duration_minutes),
    max_participants: Number(d.max_participants),
    gallery_url: d.gallery_url.trim() || null,
  };
}

/**
 * Etkinlik formu (ekleme ve düzenleme). Aynı yer ve saatte onaylı etkinlik varsa backend
 * 409 event_conflict döner (M28, FR-50): çakışanlar listelenir, yönetici onaylayıp kaydedebilir.
 */
function EventForm({
  initial,
  label,
  submitText,
  onSave,
  onCancel,
}: {
  initial: Draft;
  label: string;
  submitText: string;
  /** confirm=true: çakışma uyarısı onaylandı. Kaydedilen etkinliği döndürür. */
  onSave: (draft: Draft, confirm: boolean, image: File | null) => Promise<void>;
  onCancel: () => void;
}) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [draft, setDraft] = useState(initial);
  const [image, setImage] = useState<File | null>(null);
  const [conflicts, setConflicts] = useState<{ id: number; title: string }[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const set = (k: keyof Draft) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    setDraft((d) => ({ ...d, [k]: e.target.value }));
    setConflicts(null);
  };

  async function save(confirm: boolean) {
    setBusy(true);
    setError(null);
    try {
      await onSave(draft, confirm, image);
    } catch (e) {
      if (e instanceof ApiError && e.code === "event_conflict") {
        setConflicts(Array.isArray(e.details) ? (e.details as { id: number; title: string }[]) : []);
      } else {
        setError(errorText(e));
      }
    } finally {
      setBusy(false);
    }
  }

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void save(false);
  };

  return (
    <form className="form admin-form club-admin__form" onSubmit={submit} aria-label={label}>
      {error && (
        <p className="alert alert--error" role="alert">
          {error}
        </p>
      )}
      <label className="field">
        <span>{t("clubAdmin.events.title")}</span>
        <input required minLength={2} maxLength={200} value={draft.title} onChange={set("title")} />
      </label>
      <label className="field">
        <span>{t("teams.description")}</span>
        <textarea rows={4} value={draft.description} onChange={set("description")} />
      </label>
      <label className="field">
        <span>{t("clubAdmin.events.location")}</span>
        <input maxLength={200} value={draft.location} onChange={set("location")} />
      </label>
      <div className="club-admin__row">
        <label className="field">
          <span>{t("clubAdmin.events.date")}</span>
          <input type="date" required value={draft.event_date} onChange={set("event_date")} />
        </label>
        <label className="field">
          <span>{t("clubAdmin.events.time")}</span>
          <input type="time" required value={draft.event_time} onChange={set("event_time")} />
        </label>
      </div>
      <div className="club-admin__row">
        <label className="field">
          <span>{t("clubAdmin.events.duration")}</span>
          <input
            type="number"
            required
            min={15}
            max={1440}
            step={5}
            value={draft.duration_minutes}
            onChange={set("duration_minutes")}
          />
        </label>
        <label className="field">
          <span>{t("clubAdmin.events.capacity")}</span>
          <input
            type="number"
            required
            min={1}
            max={100000}
            value={draft.max_participants}
            onChange={set("max_participants")}
          />
        </label>
      </div>
      <label className="field">
        <span>
          {t("clubAdmin.events.gallery")} <small>({t("common.optional")})</small>
        </span>
        <input
          type="url"
          placeholder="https://drive.google.com/…"
          value={draft.gallery_url}
          onChange={set("gallery_url")}
        />
        <small className="field-hint">{t("clubAdmin.events.galleryHint")}</small>
      </label>
      <label className="field">
        <span>
          {t("clubAdmin.image")} <small>({t("common.optional")})</small>
        </span>
        <input type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setImage(e.target.files?.[0] ?? null)} />
      </label>

      {conflicts && (
        <div className="alert alert--warning" role="alert">
          <p>{t("clubAdmin.events.conflict")}</p>
          {conflicts.length > 0 && (
            <ul>
              {conflicts.map((c) => (
                <li key={c.id}>{c.title}</li>
              ))}
            </ul>
          )}
          <button type="button" className="btn btn--primary" disabled={busy} onClick={() => void save(true)}>
            {t("clubAdmin.events.saveAnyway")}
          </button>
        </div>
      )}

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

/** Kulüp etkinlikleri (M06, FR-12): ekleme, düzenleme, silme, görsel; yoklama ekranına bağlantı. */
export default function ClubEventsPage() {
  const { t } = useTranslation();
  return <ClubAdminShell title={t("pages.clubAdminEvents")}>{(club) => <Events club={club} />}</ClubAdminShell>;
}

function Events({ club }: { club: Club }) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { busy, msg, setMsg, run } = useAction();
  const [status, setStatus] = useState<(typeof STATUSES)[number]>("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Schemas["EventPage"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api.GET("/api/v1/events", {
        params: { query: { club_id: club.id, status: status || undefined, include_pending: true, page, size: PAGE_SIZE } },
      });
      setData(unwrap(r));
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [club.id, status, page]);

  useEffect(() => {
    void load();
  }, [load]);

  async function withImage(e: Event, image: File | null): Promise<void> {
    if (image) await uploadImage("events", e.id, image);
  }

  const create = async (d: Draft, confirm: boolean, image: File | null) => {
    const e = unwrap(await api.POST("/api/v1/events", { body: { ...toBody(d), confirm_conflict: confirm } }));
    setCreating(false);
    try {
      await withImage(e, image);
      setMsg({ kind: "success", text: t("clubAdmin.events.created", { title: e.title }) });
    } catch (err) {
      // Etkinlik kaydedildi; yalnızca görsel yüklenemedi
      setMsg({ kind: "error", text: `${t("clubAdmin.events.created", { title: e.title })} ${errorText(err)}` });
    }
    await load();
  };

  const update = (original: Event) => async (d: Draft, confirm: boolean, image: File | null) => {
    // Yalnızca değişen alanlar gönderilir: backend yer/saat gelince çakışmayı yeniden denetler,
    // böylece yalnızca kontenjanı değişen etkinlikte uyarı tekrar çıkmaz.
    const before = toBody(toDraft(original));
    const after = toBody(d);
    const changed = Object.fromEntries(
      Object.entries(after).filter(([k, v]) => before[k as keyof typeof before] !== v),
    ) as Partial<typeof after>;
    const e = unwrap(
      await api.PATCH("/api/v1/events/{event_id}", {
        params: { path: { event_id: original.id } },
        body: { ...changed, confirm_conflict: confirm },
      }),
    );
    setEditing(null);
    try {
      await withImage(e, image);
      setMsg({ kind: "success", text: t("clubAdmin.events.updated", { title: e.title }) });
    } catch (err) {
      setMsg({ kind: "error", text: `${t("clubAdmin.events.updated", { title: e.title })} ${errorText(err)}` });
    }
    await load();
  };

  const remove = (e: Event) => {
    if (!window.confirm(t("clubAdmin.events.deleteConfirm", { title: e.title }))) return;
    void run(async () => {
      unwrap(await api.DELETE("/api/v1/events/{event_id}", { params: { path: { event_id: e.id } } }));
      if (data && data.items.length === 1 && page > 1) setPage(page - 1);
      else await load();
      return t("clubAdmin.events.deleted", { title: e.title });
    });
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <>
      <FlashMessage msg={msg} />
      {creating ? (
        <section className="panel">
          <h2>{t("clubAdmin.events.new")}</h2>
          <p className="field-hint">{t("clubAdmin.events.approvalHint")}</p>
          <EventForm
            initial={EMPTY}
            label={t("clubAdmin.events.new")}
            submitText={t("clubAdmin.events.create")}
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
            {t("clubAdmin.events.new")}
          </button>
          <label className="field">
            <span className="visually-hidden">{t("clubAdmin.events.filter")}</span>
            <select
              value={status}
              onChange={(e) => {
                setStatus(e.target.value as (typeof STATUSES)[number]);
                setPage(1);
              }}
            >
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {s ? t(`events.status.${s}`) : t("clubAdmin.events.all")}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}

      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState title={t("clubAdmin.events.empty")} />
      ) : (
        <>
          <ul className="admin-list">
            {data.items.map((e) =>
              editing === e.id ? (
                <li key={e.id} className="admin-item">
                  <EventForm
                    initial={toDraft(e)}
                    label={t("clubAdmin.events.editLabel", { title: e.title })}
                    submitText={t("profile.save")}
                    onSave={update(e)}
                    onCancel={() => setEditing(null)}
                  />
                </li>
              ) : (
                <li key={e.id} className="admin-item">
                  <div className="club-row">
                    <Link to={`/events/${e.id}`} className="admin-item__title">
                      {e.title}
                    </Link>
                    <span className="club-row__meta">
                      {e.event_date} · {shortTime(e.event_time)}
                      {e.location && ` · ${e.location}`} · {t("eventDetail.seats", { registered: e.registered_count, max: e.max_participants })}
                    </span>
                    <span className="club-card__meta">
                      {e.is_approved ? (
                        <>
                          <EventStatusBadge status={e.status} />
                          {e.status === "upcoming" && e.registered_count >= e.max_participants && (
                            <StatusBadge status="full" />
                          )}
                        </>
                      ) : (
                        <span className="badge badge--pending">{t("status.pending")}</span>
                      )}
                    </span>
                  </div>
                  <div className="admin-item__actions">
                    {e.is_approved && (
                      <Link to={`/club-admin/events/${e.id}/attendance`} className="btn btn--ghost">
                        {t("clubAdmin.events.attendance")}
                      </Link>
                    )}
                    <button
                      type="button"
                      className="btn btn--ghost"
                      disabled={busy}
                      aria-label={t("clubAdmin.events.editLabel", { title: e.title })}
                      onClick={() => {
                        setMsg(null);
                        setCreating(false);
                        setEditing(e.id);
                      }}
                    >
                      {t("systemAdmin.students.edit")}
                    </button>
                    {/* Geçmiş etkinlik silinmez: yoklama/sertifika kaydı korunur (backend 409) */}
                    {e.status !== "past" && (
                      <button
                        type="button"
                        className="btn btn--danger"
                        disabled={busy}
                        aria-label={t("clubAdmin.events.deleteLabel", { title: e.title })}
                        onClick={() => remove(e)}
                      >
                        {t("systemAdmin.delete")}
                      </button>
                    )}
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
