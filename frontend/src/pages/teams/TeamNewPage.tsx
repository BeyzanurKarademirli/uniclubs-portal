import { useState, type FormEvent, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { api, unwrap } from "../../api/client";
import { useApiError } from "../../hooks/useApiError";
import { COMPETITIONS, type Competition } from "./teams";
import "./Teams.css";

const MAX_ROLES = 10;

/** Proje ekibi ilanı oluşturma (M16). */
export default function TeamNewPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const navigate = useNavigate();
  const [title, setTitle] = useState("");
  const [competition, setCompetition] = useState<Competition>("TEKNOFEST");
  const [description, setDescription] = useState("");
  const [roles, setRoles] = useState<string[]>([]);
  const [roleInput, setRoleInput] = useState("");
  // Metin olarak tutulur: kullanıcı kutuyu silip yeni sayı yazabilsin; sınır gönderirken/çıkarken uygulanır
  const [needed, setNeeded] = useState("1");
  const clampNeeded = (v: string) => String(Math.min(20, Math.max(1, Math.round(Number(v)) || 1)));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function addRole() {
    const r = roleInput.trim();
    if (!r || roles.includes(r) || roles.length >= MAX_ROLES) return;
    setRoles([...roles, r]);
    setRoleInput("");
  }

  function onRoleKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      addRole();
    }
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const pending = roleInput.trim();
      const allRoles = pending && !roles.includes(pending) ? [...roles, pending] : roles;
      const team = unwrap(
        await api.POST("/api/v1/teams", {
          body: {
            title: title.trim(),
            competition,
            description: description.trim(),
            needed_roles: allRoles.slice(0, MAX_ROLES),
            needed_count: Number(clampNeeded(needed)),
          },
        }),
      );
      navigate(`/teams/${team.id}`, { replace: true });
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <section className="auth-card">
      <h1>{t("pages.teamNew")}</h1>
      <form className="form" onSubmit={submit}>
        {error && (
          <p className="alert alert--error" role="alert">
            {error}
          </p>
        )}
        <label className="field">
          <span>{t("teams.titleLabel")}</span>
          <input
            required
            minLength={2}
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </label>
        <label className="field">
          <span>{t("teams.competition")}</span>
          <select value={competition} onChange={(e) => setCompetition(e.target.value as Competition)}>
            {COMPETITIONS.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{t("teams.description")}</span>
          <textarea
            rows={5}
            maxLength={3000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
        <div className="field">
          <label htmlFor="team-role">{t("teams.neededRoles")}</label>
          <div className="role-input">
            <input
              id="team-role"
              value={roleInput}
              maxLength={60}
              placeholder={t("teams.rolePlaceholder")}
              aria-describedby="team-role-hint"
              onChange={(e) => setRoleInput(e.target.value)}
              onKeyDown={onRoleKey}
            />
            <button
              type="button"
              className="btn btn--ghost"
              onClick={addRole}
              disabled={roles.length >= MAX_ROLES}
            >
              {t("teams.addRole")}
            </button>
          </div>
          <small id="team-role-hint">{t("teams.roleHint", { max: MAX_ROLES })}</small>
          {roles.length > 0 && (
            <ul className="role-list">
              {roles.map((r) => (
                <li key={r} className="role">
                  {r}
                  <button
                    type="button"
                    className="role__remove"
                    aria-label={t("teams.removeRole", { role: r })}
                    onClick={() => setRoles(roles.filter((x) => x !== r))}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <label className="field">
          <span>{t("teams.neededCount")}</span>
          <input
            type="number"
            min={1}
            max={20}
            required
            inputMode="numeric"
            value={needed}
            onChange={(e) => setNeeded(e.target.value)}
            onBlur={() => setNeeded(clampNeeded(needed))}
          />
        </label>
        <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
          {busy ? t("common.loading") : t("teams.publish")}
        </button>
      </form>
    </section>
  );
}
