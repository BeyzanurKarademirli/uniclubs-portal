import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap } from "../../api/client";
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

/**
 * Kulüp yönetimi (M03, FR-06): tüm kulüpler (onaysızlar dahil), onaylama, silme ve
 * yönetici hesabıyla birlikte yeni kulüp ekleme (admin eklediği kulüp doğrudan onaylıdır).
 */
export default function SystemClubsPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { clubs, reload } = useAllClubs();
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(EMPTY);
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
            manager_password: form.manager_password,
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
              <p className="field-hint">{t("systemAdmin.managerHint")}</p>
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
