import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";
import { ApiError } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { useApiError } from "../hooks/useApiError";

export default function LoginPage() {
  const { t } = useTranslation();
  const { login } = useAuth();
  const errorText = useApiError();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [unverified, setUnverified] = useState(false);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setUnverified(false);
    setBusy(true);
    try {
      // Başarılı girişte GuestOnlyRoute kullanıcıyı geldiği sayfaya yönlendirir.
      await login(email, password);
    } catch (err) {
      setError(errorText(err));
      // Yalnız doğru parolada gelir (yanlış parolada 401): yeniden gönderme bağlantısı gösterilir.
      setUnverified(err instanceof ApiError && err.code === "email_not_verified");
      setBusy(false);
    }
  }

  return (
    <section className="auth-card">
      <img className="auth-card__logo" src="/brand/firat-logo-320.png" alt={t("app.university")} width={96} height={96} />
      <h1>{t("pages.login")}</h1>
      <form className="form" onSubmit={onSubmit} noValidate={false}>
        {error && (
          <p className="alert alert--error" role="alert">
            {error}
          </p>
        )}
        {unverified && (
          <p className="auth-card__switch">
            <Link to="/verify-email" state={{ email: email.trim() }}>
              {t("verifyEmail.resendLink")}
            </Link>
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
        <label className="field">
          <span>{t("auth.password")}</span>
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
          {busy ? t("common.loading") : t("nav.login")}
        </button>
      </form>
      <p className="auth-card__switch">
        <Link to="/forgot-password">{t("auth.forgotPassword")}</Link>
      </p>
      <p className="auth-card__switch">
        {t("auth.noAccount")}{" "}
        <Link to="/register" state={location.state}>
          {t("nav.register")}
        </Link>
      </p>
    </section>
  );
}
