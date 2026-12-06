import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useSearchParams } from "react-router";
import { api, unwrap } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { useApiError } from "../hooks/useApiError";

/**
 * E-posta doğrulama (D-023). `/verify-email?token=...` e-postadaki bağlantıdır: jeton yalnız
 * düğmeye basınca gönderilir (bağlantı önizleyicileri jetonu tüketmesin). Jetonsuz açılırsa
 * yeni bağlantı isteme formu gösterilir; yanıt hesap olsa da olmasa da aynıdır.
 */
export default function VerifyEmailPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { refresh } = useAuth();
  const token = useSearchParams()[0].get("token");
  const location = useLocation();
  const initialEmail = (location.state as { email?: string } | null)?.email ?? "";
  const [email, setEmail] = useState(initialEmail);
  const [verified, setVerified] = useState(false);
  const [resent, setResent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function confirm() {
    if (!token) return;
    setError(null);
    setBusy(true);
    try {
      unwrap(await api.POST("/api/v1/auth/verify-email/confirm", { body: { token } }));
      setVerified(true);
      // E-posta değişimi onaylandıysa tüm oturumlar düştü: açık oturum varsa yerelde de kapanır.
      await refresh().catch(() => undefined);
    } catch (err) {
      setError(errorText(err)); // invalid_verification_token, duplicate_email, rate_limit_exceeded
    } finally {
      setBusy(false);
    }
  }

  async function resend(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      unwrap(
        await api.POST("/api/v1/auth/verify-email/resend", { body: { email: email.trim() } }),
      );
      setResent(true);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  const resendForm = resent ? (
    <p className="alert alert--success" role="status">
      {t("verifyEmail.resent")}
    </p>
  ) : (
    <form className="form" onSubmit={resend}>
      <p>{t("verifyEmail.resendIntro")}</p>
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
        {busy ? t("common.loading") : t("verifyEmail.resendButton")}
      </button>
    </form>
  );

  return (
    <section className="auth-card">
      <h1>{t("pages.verifyEmail")}</h1>
      {error && (
        <p className="alert alert--error" role="alert">
          {error}
        </p>
      )}
      {token && verified ? (
        <p className="alert alert--success" role="status">
          {t("verifyEmail.done")}
        </p>
      ) : token && !error ? (
        <div className="form">
          <p>{t("verifyEmail.confirmIntro")}</p>
          <button
            type="button"
            className="btn btn--primary btn--block"
            disabled={busy}
            onClick={confirm}
          >
            {busy ? t("common.loading") : t("verifyEmail.confirmButton")}
          </button>
        </div>
      ) : (
        resendForm
      )}
      <p className="auth-card__switch">
        <Link to="/login">{t("auth.backToLogin")}</Link>
      </p>
    </section>
  );
}
