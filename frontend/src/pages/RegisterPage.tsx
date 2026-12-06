import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";
import { useAuth } from "../auth/AuthContext";
import { useApiError } from "../hooks/useApiError";

export default function RegisterPage() {
  const { t } = useTranslation();
  const { register } = useAuth();
  const errorText = useApiError();
  const location = useLocation();
  const [form, setForm] = useState({ full_name: "", email: "", password: "", student_id: "" });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Doğrulama açıksa: "e-postanı kontrol et" ekranı (adres bilgisi yalnız bu tarayıcıda)
  const [sentTo, setSentTo] = useState<string | null>(null);

  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const result = await register({
        full_name: form.full_name.trim(),
        email: form.email.trim(),
        password: form.password,
        student_id: form.student_id.trim() || undefined,
      });
      if (result === "verification_sent") {
        setSentTo(form.email.trim());
        setForm((f) => ({ ...f, password: "" }));
        setBusy(false);
      }
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  if (sentTo) {
    return (
      <section className="auth-card">
        <h1>{t("verifyEmail.checkTitle")}</h1>
        <p className="alert alert--success" role="status">
          {t("verifyEmail.checkText", { email: sentTo })}
        </p>
        <p className="field-hint">{t("verifyEmail.checkHint")}</p>
        <p className="auth-card__switch">
          <Link to="/verify-email" state={{ email: sentTo }}>
            {t("verifyEmail.resendLink")}
          </Link>
        </p>
        <p className="auth-card__switch">
          <Link to="/login">{t("auth.backToLogin")}</Link>
        </p>
      </section>
    );
  }

  return (
    <section className="auth-card">
      <img className="auth-card__logo" src="/brand/firat-logo-320.png" alt={t("app.university")} width={96} height={96} />
      <h1>{t("pages.register")}</h1>
      <form className="form" onSubmit={onSubmit}>
        {error && (
          <p className="alert alert--error" role="alert">
            {error}
          </p>
        )}
        <label className="field">
          <span>{t("auth.fullName")}</span>
          <input
            autoComplete="name"
            required
            minLength={2}
            maxLength={150}
            value={form.full_name}
            onChange={set("full_name")}
          />
        </label>
        <label className="field">
          <span>{t("auth.email")}</span>
          <input
            type="email"
            autoComplete="email"
            required
            value={form.email}
            onChange={set("email")}
          />
        </label>
        <div className="field">
          <label htmlFor="register-password">{t("auth.password")}</label>
          <input
            id="register-password"
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            maxLength={72}
            aria-describedby="password-hint"
            value={form.password}
            onChange={set("password")}
          />
          <small id="password-hint">{t("auth.passwordHint")}</small>
        </div>
        <label className="field">
          <span>
            {t("auth.studentId")} <small>({t("common.optional")})</small>
          </span>
          <input
            inputMode="numeric"
            maxLength={30}
            value={form.student_id}
            onChange={set("student_id")}
          />
        </label>
        <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
          {busy ? t("common.loading") : t("nav.register")}
        </button>
      </form>
      <p className="field-hint auth-card__privacy">
        {t("auth.privacyBefore")}{" "}
        <Link to="/privacy" target="_blank" rel="noopener noreferrer">
          {t("auth.privacyLink")}
          <span className="visually-hidden"> ({t("common.opensInNewTab")})</span>
        </Link>
        {t("auth.privacyAfter")}
      </p>
      <p className="auth-card__switch">
        {t("auth.haveAccount")}{" "}
        <Link to="/login" state={location.state}>
          {t("nav.login")}
        </Link>
      </p>
    </section>
  );
}
