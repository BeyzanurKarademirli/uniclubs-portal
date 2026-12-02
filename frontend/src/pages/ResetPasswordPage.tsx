import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { api, unwrap } from "../api/client";
import { useApiError } from "../hooks/useApiError";

/** E-postadaki bağlantının açtığı sayfa: /reset-password?token=... (backend: FRONTEND_URL). */
export default function ResetPasswordPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const token = useSearchParams()[0].get("token");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setError(null);
    if (password !== again) {
      setError(t("auth.passwordMismatch"));
      return;
    }
    setBusy(true);
    try {
      unwrap(
        await api.POST("/api/v1/auth/password-reset/confirm", {
          body: { token, new_password: password },
        }),
      );
      setDone(true);
    } catch (err) {
      setError(errorText(err)); // invalid_reset_token, validation_error, rate_limit_exceeded
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="auth-card">
      <h1>{t("pages.resetPassword")}</h1>
      {!token ? (
        <>
          <p className="alert alert--error" role="alert">
            {t("auth.resetLinkMissing")}
          </p>
          <p className="auth-card__switch">
            <Link to="/forgot-password">{t("auth.requestNewLink")}</Link>
          </p>
        </>
      ) : done ? (
        <>
          <p className="alert alert--success" role="status">
            {t("auth.resetDone")}
          </p>
          <p className="auth-card__switch">
            <Link to="/login">{t("nav.login")}</Link>
          </p>
        </>
      ) : (
        <form className="form" onSubmit={onSubmit}>
          {error && (
            <p className="alert alert--error" role="alert">
              {error}
            </p>
          )}
          <div className="field">
            <label htmlFor="reset-password">{t("auth.newPassword")}</label>
            <input
              id="reset-password"
              type="password"
              autoComplete="new-password"
              required
              minLength={8}
              maxLength={72}
              aria-describedby="reset-password-hint"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <small id="reset-password-hint">{t("auth.passwordHint")}</small>
          </div>
          <label className="field">
            <span>{t("auth.newPasswordAgain")}</span>
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={8}
              maxLength={72}
              value={again}
              onChange={(e) => setAgain(e.target.value)}
            />
          </label>
          <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
            {busy ? t("common.loading") : t("auth.resetPasswordButton")}
          </button>
          {error && (
            <p className="auth-card__switch">
              <Link to="/forgot-password">{t("auth.requestNewLink")}</Link>
            </p>
          )}
        </form>
      )}
    </section>
  );
}
