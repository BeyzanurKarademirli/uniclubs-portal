import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { api, unwrap } from "../api/client";
import { useApiError } from "../hooks/useApiError";

/** "Parolamı unuttum": e-postaya sıfırlama bağlantısı ister. Yanıt hesap olsa da olmasa da aynıdır. */
export default function ForgotPasswordPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      unwrap(
        await api.POST("/api/v1/auth/password-reset/request", { body: { email: email.trim() } }),
      );
      setSent(true);
    } catch (err) {
      setError(errorText(err)); // ör. 429 rate_limit_exceeded
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="auth-card">
      <h1>{t("pages.forgotPassword")}</h1>
      {sent ? (
        <p className="alert alert--success" role="status">
          {t("auth.resetSent")}
        </p>
      ) : (
        <form className="form" onSubmit={onSubmit}>
          <p>{t("auth.forgotIntro")}</p>
          {error && (
            <p className="alert alert--error" role="alert">
              {error}
            </p>
          )}
          <label className="field">
            <span>{t("auth.email")}</span>
            <input
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
            {busy ? t("common.loading") : t("auth.sendResetLink")}
          </button>
        </form>
      )}
      <p className="auth-card__switch">
        <Link to="/login">{t("auth.backToLogin")}</Link>
      </p>
    </section>
  );
}
