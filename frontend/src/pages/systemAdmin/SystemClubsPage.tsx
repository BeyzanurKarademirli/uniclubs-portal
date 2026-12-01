import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import { useApiError } from "../../hooks/useApiError";
import SystemAdminNav from "./SystemAdminNav";
import { useAllClubs } from "./useClubNames";
import "../../styles/admin.css";
import "./SystemAdmin.css";

const EMPTY = {
  name: "",
  category: "",
  description: "",
  website_url: "",
  manager_email: "",
  manager_password: "",
};

type Club = Schemas["ClubOut"];
const EMPTY_EDIT = { name: "", category: "", description: "", website_url: "" };

/**
 * Kulüp yönetimi (M03, FR-06, FR-46): tüm kulüpler (pasif/onaysızlar dahil), onaylama,
 * düzenleme, pasifleştirme, yönetici devri, silme; yeni kulüp ekleme (yeni hesap ya da
 * kayıtlı bir kullanıcı yönetici olur; admin eklediği kulüp doğrudan onaylıdır).
 */
export default function SystemClubsPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { clubs, reload } = useAllClubs();
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(EMPTY);
  const [existingManager, setExistingManager] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [edit, setEdit] = useState(EMPTY_EDIT);
  const [transfer, setTransfer] = useState<{ id: number; email: string } | null>(null);
  const [msg, setMsg] = useState<{ kind: "error" | "success"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const set = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm((f) => ({ ...f, [k]: e.target.value }));

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMsg(null);
    try {
      const text = await action();
      await reload();
      setMsg({ kind: "success", text });
    } catch (e) {
      setMsg({ kind: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  const create = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const club = unwrap(
        await api.POST("/api/v1/clubs", {
          body: {
            name: form.name.trim(),
            category: form.category.trim() || "General",
            description: form.description.trim(),
            website_url: form.website_url.trim() || null,
            manager_email: form.manager_email.trim(),
            manager_password: existingManager ? null : form.manager_password,
          },
        }),
      );
      setForm(EMPTY);
      setShowForm(false);
      return t("systemAdmin.clubCreated", { name: club.name, email: form.manager_email.trim() });
    });
  };

  const approve = (id: number, name: string) =>
    run(async () => {
      unwrap(await api.POST("/api/v1/clubs/{club_id}/approve", { params: { path: { club_id: id } } }));
      return t("systemAdmin.clubApproved", { name });
    });

  const startEdit = (c: Club) => {
    setTransfer(null);
    setEditing(c.id);
    setEdit({
      name: c.name,
      category: c.category,
      description: c.description,
      website_url: c.website_url ?? "",
    });
  };

  const saveEdit = (e: FormEvent, c: Club) => {
    e.preventDefault();
    void run(async () => {
      unwrap(
        await api.PATCH("/api/v1/clubs/{club_id}", {
          params: { path: { club_id: c.id } },
          body: {
            name: edit.name.trim(),
            category: edit.category.trim() || "General",
            description: edit.description.trim(),
            website_url: edit.website_url.trim() || null,
          },
        }),
      );
      setEditing(null);
      return t("systemAdmin.clubUpdated", { name: edit.name.trim() });
    });
  };

  const toggleActive = (c: Club) =>
    run(async () => {
      unwrap(
        await api.PATCH("/api/v1/clubs/{club_id}", {
          params: { path: { club_id: c.id } },
          body: { is_active: !c.is_active },
        }),
      );
      return t(c.is_active ? "systemAdmin.clubDeactivated" : "systemAdmin.clubActivated", {
        name: c.name,
      });
    });

  const saveTransfer = (e: FormEvent, c: Club) => {
    e.preventDefault();
    if (!transfer) return;
    void run(async () => {
      unwrap(
        await api.PATCH("/api/v1/clubs/{club_id}/manager", {
          params: { path: { club_id: c.id } },
          body: { email: transfer.email.trim() },
        }),
      );
      setTransfer(null);
      return t("systemAdmin.managerAssigned", { name: c.name, email: transfer.email.trim() });
    });
  };

  const remove = (id: number, name: string) => {
    if (!window.confirm(t("systemAdmin.clubDeleteConfirm", { name }))) return;
    void run(async () => {
      unwrap(await api.DELETE("/api/v1/clubs/{club_id}", { params: { path: { club_id: id } } }));
      return t("systemAdmin.clubDeleted", { name });
    });
  };

  return (
    <section>
      <div className="page-heading">
        <h1>{t("pages.systemAdminClubs")}</h1>
        {!showForm && (
          <button type="button" className="btn btn--primary" onClick={() => setShowForm(true)}>
            {t("systemAdmin.addClub")}
          </button>
        )}
      </div>
      <SystemAdminNav />

      {msg && (
        <p className={`alert alert--${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          {msg.text}
        </p>
      )}

      {showForm && (
        <section className="panel">
          <h2>{t("systemAdmin.addClub")}</h2>
          <form className="form admin-form" onSubmit={create}>
            <label className="field">
              <span>{t("systemAdmin.clubName")}</span>
              <input required minLength={2} maxLength={150} value={form.name} onChange={set("name")} />
            </label>
            <label className="field">
              <span>{t("clubs.category")}</span>
              <input maxLength={60} placeholder="General" value={form.category} onChange={set("category")} />
            </label>
            <label className="field">
              <span>{t("teams.description")}</span>
              <textarea rows={3} value={form.description} onChange={set("description")} />
            </label>
            <label className="field">
              <span>
                {t("systemAdmin.website")} <small>({t("common.optional")})</small>
              </span>
              <input type="url" placeholder="https://" value={form.website_url} onChange={set("website_url")} />
            </label>
            <fieldset className="admin-form__group">
              <legend>{t("systemAdmin.managerAccount")}</legend>
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={existingManager}
                  onChange={(e) => setExistingManager(e.target.checked)}
                />
                {t("systemAdmin.useExistingAccount")}
              </label>
              <p className="field-hint">
                {existingManager ? t("systemAdmin.existingHint") : t("systemAdmin.managerHint")}
              </p>
              <label className="field">
                <span>{t("auth.email")}</span>
                <input
                  type="email"
                  required
                  autoComplete="off"
                  value={form.manager_email}
                  onChange={set("manager_email")}
                />
              </label>
              {!existingManager && (
                <label className="field">
                  <span>{t("systemAdmin.initialPassword")}</span>
                  <input
                    type="password"
                    required
                    minLength={8}
                    maxLength={72}
                    autoComplete="new-password"
                    value={form.manager_password}
                    onChange={set("manager_password")}
                  />
                </label>
              )}
            </fieldset>
            <div className="admin-item__actions">
              <button type="submit" className="btn btn--primary" disabled={busy}>
                {t("systemAdmin.createClub")}
              </button>
              <button
                type="button"
                className="btn btn--ghost"
                onClick={() => {
                  setShowForm(false);
                  setForm(EMPTY);
                }}
              >
                {t("common.cancel")}
              </button>
            </div>
          </form>
        </section>
      )}

      {!clubs ? (
        <p role="status">{t("common.loading")}</p>
      ) : (
        <ul className="admin-list">
          {clubs.map((c) => (
            <li key={c.id} className="admin-item">
              <div>
                <Link to={`/clubs/${c.id}`} className="admin-item__title">
                  {c.name}
                </Link>
                <p className="club-card__meta">
                  <span className="tag">{c.category}</span>
                  {!c.is_approved && (
                    <span className="badge badge--pending">{t("status.pending")}</span>
                  )}
                  {!c.is_active && <span className="badge badge--ended">{t("systemAdmin.inactive")}</span>}
                </p>
                <p className="field-hint">
                  {c.manager_email
                    ? t("systemAdmin.managerIs", { email: c.manager_email })
                    : t("systemAdmin.noManager")}
                  {" · "}
                  {t("home.members", { count: c.member_count })}
                </p>
                {editing === c.id && (
                  <form className="form admin-form" onSubmit={(e) => saveEdit(e, c)}>
                    <label className="field">
                      <span>{t("systemAdmin.clubName")}</span>
                      <input
                        required
                        minLength={2}
                        maxLength={150}
                        value={edit.name}
                        onChange={(e) => setEdit({ ...edit, name: e.target.value })}
                      />
                    </label>
                    <label className="field">
                      <span>{t("clubs.category")}</span>
                      <input
                        maxLength={60}
                        value={edit.category}
                        onChange={(e) => setEdit({ ...edit, category: e.target.value })}
                      />
                    </label>
                    <label className="field">
                      <span>{t("teams.description")}</span>
                      <textarea
                        rows={3}
                        value={edit.description}
                        onChange={(e) => setEdit({ ...edit, description: e.target.value })}
                      />
                    </label>
                    <label className="field">
                      <span>
                        {t("systemAdmin.website")} <small>({t("common.optional")})</small>
                      </span>
                      <input
                        type="url"
                        placeholder="https://"
                        value={edit.website_url}
                        onChange={(e) => setEdit({ ...edit, website_url: e.target.value })}
                      />
                    </label>
                    <div className="admin-item__actions">
                      <button type="submit" className="btn btn--primary" disabled={busy}>
                        {t("common.save")}
                      </button>
                      <button type="button" className="btn btn--ghost" onClick={() => setEditing(null)}>
                        {t("common.cancel")}
                      </button>
                    </div>
                  </form>
                )}
                {transfer?.id === c.id && (
                  <form className="form admin-form" onSubmit={(e) => saveTransfer(e, c)}>
                    <label className="field">
                      <span>{t("systemAdmin.newManagerEmail")}</span>
                      <input
                        type="email"
                        required
                        autoComplete="off"
                        value={transfer.email}
                        onChange={(e) => setTransfer({ id: c.id, email: e.target.value })}
                      />
                    </label>
                    <p className="field-hint">{t("systemAdmin.transferHint")}</p>
                    <div className="admin-item__actions">
                      <button type="submit" className="btn btn--primary" disabled={busy}>
                        {t("systemAdmin.assignManager")}
                      </button>
                      <button type="button" className="btn btn--ghost" onClick={() => setTransfer(null)}>
                        {t("common.cancel")}
                      </button>
                    </div>
                  </form>
                )}
              </div>
              <div className="admin-item__actions">
                {!c.is_approved && (
                  <button
                    type="button"
                    className="btn btn--primary"
                    disabled={busy}
                    onClick={() => void approve(c.id, c.name)}
                  >
                    {t("systemAdmin.approve")}
                  </button>
                )}
                <button type="button" className="btn btn--ghost" disabled={busy} onClick={() => startEdit(c)}>
                  {t("systemAdmin.edit")}
                </button>
                <button
                  type="button"
                  className="btn btn--ghost"
                  disabled={busy}
                  onClick={() => {
                    setEditing(null);
                    setTransfer({ id: c.id, email: "" });
                  }}
                >
                  {t("systemAdmin.changeManager")}
                </button>
                <button
                  type="button"
                  className="btn btn--ghost"
                  disabled={busy}
                  onClick={() => void toggleActive(c)}
                >
                  {c.is_active ? t("systemAdmin.deactivate") : t("systemAdmin.activate")}
                </button>
                <button
                  type="button"
                  className="btn btn--danger"
                  disabled={busy}
                  onClick={() => remove(c.id, c.name)}
                >
                  {t("systemAdmin.delete")}
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
