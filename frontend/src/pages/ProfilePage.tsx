import BadgeList from "../components/BadgeList";
import { startTransition, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";
import { api, unwrap } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { useApiError } from "../hooks/useApiError";

type Form = {
  full_name: string;
  email: string;
  student_id: string;
  department: string;
  faculty: string;
  grade: string;
  current_password: string;
};

/** Profil (M01, FR-02): bilgileri düzenleme ve hesabı silme (KVKK). */
export default function ProfilePage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { refresh, clear } = useAuth();
  const navigate = useNavigate();
  const [form, setForm] = useState<Form | null>(null);
  const [originalEmail, setOriginalEmail] = useState("");
  // E-posta doğrulaması açıkken onay bekleyen yeni adres (D-023)
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [pw, setPw] = useState({ current: "", next: "", again: "" });
  const [pwMessage, setPwMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [pwBusy, setPwBusy] = useState(false);

  useEffect(() => {
    api
      .GET("/api/v1/users/me")
      .then(unwrap)
      .then((me) => {
        setOriginalEmail(me.email);
        setPendingEmail(me.pending_email ?? null);
        setForm({
          full_name: me.full_name ?? "",
          email: me.email,
          student_id: me.student_id ?? "",
          department: me.department ?? "",
          faculty: me.faculty ?? "",
          grade: me.grade ? String(me.grade) : "",
          current_password: "",
        });
      })
      .catch((e) => setMessage({ kind: "error", text: errorText(e) }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!form) {
    return message ? (
      <p className="alert alert--error">{message.text}</p>
    ) : (
      <p role="status">{t("common.loading")}</p>
    );
  }

  const set = (key: keyof Form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setForm((f) => (f ? { ...f, [key]: e.target.value } : f));

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    setBusy(true);
    setMessage(null);
    const emailChanging = form.email.trim().toLowerCase() !== originalEmail.toLowerCase();
    try {
      const saved = unwrap(
        await api.PATCH("/api/v1/users/me", {
          body: {
            full_name: form.full_name.trim(),
            student_id: form.student_id.trim() || null,
            department: form.department.trim(),
            faculty: form.faculty.trim(),
            grade: form.grade ? Number(form.grade) : null,
            // E-posta yalnız değişince gönderilir: aynı adresi göndermek bekleyen değişimi iptal eder
            ...(emailChanging
              ? { email: form.email.trim(), current_password: form.current_password }
              : {}),
          },
        }),
      );
      // Kaydedilen e-posta yeni referanstır; mevcut parola alanı gizlenir ve bellekte tutulmaz.
      setOriginalEmail(saved.email);
      setPendingEmail(saved.pending_email ?? null);
      setForm((f) => (f ? { ...f, email: saved.email, current_password: "" } : f));
      await refresh();
      // Doğrulama açıksa adres hemen değişmez: onay bağlantısı yeni adrese gider.
      const waiting = emailChanging && saved.pending_email;
      setMessage({
        kind: "success",
        text: waiting
          ? t("profile.emailPending", { email: saved.pending_email })
          : t("profile.saved"),
      });
    } catch (err) {
      setMessage({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  /** Onay bekleyen e-posta değişimini iptal eder (mevcut adres yeniden gönderilir). */
  async function cancelEmailChange() {
    setMessage(null);
    try {
      const saved = unwrap(await api.PATCH("/api/v1/users/me", { body: { email: originalEmail } }));
      setPendingEmail(saved.pending_email ?? null);
      setMessage({ kind: "success", text: t("profile.emailChangeCancelled") });
    } catch (err) {
      setMessage({ kind: "error", text: errorText(err) });
    }
  }

  async function changePassword(e: FormEvent) {
    e.preventDefault();
    setPwMessage(null);
    if (pw.next !== pw.again) {
      setPwMessage({ kind: "error", text: t("auth.passwordMismatch") });
      return;
    }
    setPwBusy(true);
    try {
      unwrap(
        await api.POST("/api/v1/users/me/password", {
          body: { current_password: pw.current, new_password: pw.next },
        }),
      );
    } catch (err) {
      // invalid_current_password, same_password, validation_error, rate_limit_exceeded
      setPwMessage({ kind: "error", text: errorText(err) });
      setPwBusy(false);
      return;
    }
    setPw({ current: "", next: "", again: "" });
    setPwBusy(false);
    setPwMessage({ kind: "success", text: t("profile.passwordChanged") });
    try {
      // token_version arttı: backend bu oturumun çerezini yeniler, diğer cihazlar düşer.
      await refresh();
    } catch {
      // Yenilenen oturum doğrulanamadıysa yeniden giriş istenir.
      startTransition(() => {
        navigate("/login", { replace: true });
        clear();
      });
    }
  }

  /** Tüm cihazlardan çıkış (D-025): normal çıkış yalnız bu cihazı kapatır. */
  async function logoutEverywhere() {
    if (!window.confirm(t("profile.logoutAllConfirm"))) return;
    setSessionsError(null);
    try {
      unwrap(await api.POST("/api/v1/auth/logout-all"));
      startTransition(() => {
        navigate("/login", { replace: true });
        clear();
      });
    } catch (err) {
      setSessionsError(errorText(err));
    }
  }

  async function deleteAccount() {
    if (!window.confirm(t("profile.deleteConfirm"))) return;
    setDeleteError(null);
    try {
      unwrap(await api.DELETE("/api/v1/users/me"));
      // Yönlendirme ve oturum kapatma aynı geçişte işlenmeli; yoksa korumalı profil sayfası
      // oturum kapanınca ziyaretçiyi önce /login'e atar (React Router gezinmeyi geçiş olarak yapar).
      startTransition(() => {
        navigate("/", { replace: true });
        clear();
      });
    } catch (err) {
      setDeleteError(errorText(err));
    }
  }

  return (
    <section className="auth-card">
      <h1>{t("pages.profile")}</h1>
      <form className="form" onSubmit={save}>
        {message && (
          <p
            className={`alert alert--${message.kind}`}
            role={message.kind === "error" ? "alert" : "status"}
          >
            {message.text}
          </p>
        )}
        <label className="field">
          <span>{t("auth.fullName")}</span>
          <input required minLength={2} maxLength={150} value={form.full_name} onChange={set("full_name")} />
        </label>
        <label className="field">
          <span>{t("auth.email")}</span>
          <input type="email" required value={form.email} onChange={set("email")} />
        </label>
        {pendingEmail && (
          <div className="field-hint">
            <p role="status">{t("profile.pendingEmail", { email: pendingEmail })}</p>
            <button type="button" className="btn btn--ghost" onClick={cancelEmailChange}>
              {t("profile.cancelEmailChange")}
            </button>
          </div>
        )}
        {form.email.trim().toLowerCase() !== originalEmail.toLowerCase() && (
          <label className="field">
            <span>{t("profile.currentPassword")}</span>
            <input
              type="password"
              required
              autoComplete="current-password"
              value={form.current_password}
              onChange={set("current_password")}
            />
          </label>
        )}
        <label className="field">
          <span>
            {t("auth.studentId")} <small>({t("common.optional")})</small>
          </span>
          <input inputMode="numeric" maxLength={30} value={form.student_id} onChange={set("student_id")} />
        </label>
        <label className="field">
          <span>{t("profile.department")}</span>
          <input value={form.department} onChange={set("department")} />
        </label>
        <label className="field">
          <span>{t("profile.faculty")}</span>
          <input value={form.faculty} onChange={set("faculty")} />
        </label>
        <label className="field">
          <span>{t("profile.grade")}</span>
          <select value={form.grade} onChange={set("grade")}>
            <option value="">{t("profile.gradeNone")}</option>
            {[1, 2, 3, 4, 5, 6, 7, 8].map((g) => (
              <option key={g} value={g}>
                {g}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="btn btn--primary btn--block" disabled={busy}>
          {busy ? t("common.loading") : t("profile.save")}
        </button>
      </form>

      <form className="form panel" onSubmit={changePassword} aria-labelledby="change-password-title">
        <h2 id="change-password-title">{t("profile.passwordTitle")}</h2>
        <p className="field-hint">{t("profile.passwordText")}</p>
        {pwMessage && (
          <p
            className={`alert alert--${pwMessage.kind}`}
            role={pwMessage.kind === "error" ? "alert" : "status"}
          >
            {pwMessage.text}
          </p>
        )}
        <label className="field">
          <span>{t("profile.currentPasswordPlain")}</span>
          <input
            type="password"
            required
            maxLength={72}
            autoComplete="current-password"
            value={pw.current}
            onChange={(e) => setPw((p) => ({ ...p, current: e.target.value }))}
          />
        </label>
        <div className="field">
          <label htmlFor="profile-new-password">{t("auth.newPassword")}</label>
          <input
            id="profile-new-password"
            type="password"
            required
            minLength={8}
            maxLength={72}
            autoComplete="new-password"
            aria-describedby="profile-new-password-hint"
            value={pw.next}
            onChange={(e) => setPw((p) => ({ ...p, next: e.target.value }))}
          />
          <small id="profile-new-password-hint">{t("auth.passwordHint")}</small>
        </div>
        <label className="field">
          <span>{t("auth.newPasswordAgain")}</span>
          <input
            type="password"
            required
            minLength={8}
            maxLength={72}
            autoComplete="new-password"
            value={pw.again}
            onChange={(e) => setPw((p) => ({ ...p, again: e.target.value }))}
          />
        </label>
        <button type="submit" className="btn btn--primary btn--block" disabled={pwBusy}>
          {pwBusy ? t("common.loading") : t("profile.passwordButton")}
        </button>
      </form>

      <BadgeList />

      <section className="panel" aria-labelledby="sessions-title">
        <h2 id="sessions-title">{t("profile.sessionsTitle")}</h2>
        <p className="field-hint">{t("profile.sessionsText")}</p>
        {sessionsError && (
          <p className="alert alert--error" role="alert">
            {sessionsError}
          </p>
        )}
        <button type="button" className="btn btn--ghost" onClick={logoutEverywhere}>
          {t("profile.logoutAllButton")}
        </button>
      </section>

      <section className="panel danger-zone">
        <h2>{t("profile.deleteTitle")}</h2>
        <p className="field-hint">{t("profile.deleteText")}</p>
        {deleteError && (
          <p className="alert alert--error" role="alert">
            {deleteError}
          </p>
        )}
        <button type="button" className="btn btn--danger" onClick={deleteAccount}>
          {t("profile.deleteButton")}
        </button>
      </section>
    </section>
  );
}
