import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { useDebounced } from "../../hooks/useDebounced";
import SystemAdminNav from "./SystemAdminNav";
import "../../styles/admin.css";
import "./SystemAdmin.css";

const PAGE_SIZE = 20;

type Student = Schemas["StudentOut"];
type Profile = { full_name: string; student_id: string; department: string; faculty: string; grade: string };

const EMPTY_PROFILE: Profile = { full_name: "", student_id: "", department: "", faculty: "", grade: "" };

function toProfile(s: Student): Profile {
  return {
    full_name: s.full_name,
    student_id: s.student_id ?? "",
    department: s.department,
    faculty: s.faculty,
    grade: s.grade ? String(s.grade) : "",
  };
}

function profileBody(p: Profile) {
  return {
    full_name: p.full_name.trim(),
    student_id: p.student_id.trim() || null,
    department: p.department.trim() || "General",
    faculty: p.faculty.trim(),
    grade: p.grade ? Number(p.grade) : null,
  };
}

/** Ad, numara, bölüm, fakülte, sınıf alanları; ekleme ve düzenleme formlarında ortak. */
function ProfileFields({ value, onChange }: { value: Profile; onChange: (p: Profile) => void }) {
  const { t } = useTranslation();
  const set = (k: keyof Profile) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    onChange({ ...value, [k]: e.target.value });
  return (
    <>
      <label className="field">
        <span>{t("auth.fullName")}</span>
        <input required minLength={2} maxLength={150} value={value.full_name} onChange={set("full_name")} />
      </label>
      <label className="field">
        <span>
          {t("auth.studentId")} <small>({t("common.optional")})</small>
        </span>
        <input maxLength={30} value={value.student_id} onChange={set("student_id")} />
      </label>
      <label className="field">
        <span>{t("profile.department")}</span>
        <input placeholder="General" value={value.department} onChange={set("department")} />
      </label>
      <label className="field">
        <span>
          {t("profile.faculty")} <small>({t("common.optional")})</small>
        </span>
        <input value={value.faculty} onChange={set("faculty")} />
      </label>
      <label className="field">
        <span>{t("profile.grade")}</span>
        <select value={value.grade} onChange={set("grade")}>
          <option value="">{t("profile.gradeNone")}</option>
          {[1, 2, 3, 4, 5, 6, 7, 8].map((g) => (
            <option key={g} value={g}>
              {g}
            </option>
          ))}
        </select>
      </label>
    </>
  );
}

/**
 * Öğrenci yönetimi (M24, FR-45): ad / e-posta / numara ile arama, ekleme, düzenleme, silme.
 * Arama ve sayfa adres çubuğunda tutulur.
 */
export default function SystemStudentsPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const urlQ = params.get("q") ?? "";
  const [search, setSearch] = useState(urlQ);
  const q = useDebounced(search.trim());

  const [data, setData] = useState<Schemas["StudentPage"] | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [msg, setMsg] = useState<{ kind: "error" | "success"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const [showCreate, setShowCreate] = useState(false);
  const [account, setAccount] = useState({ email: "", password: "" });
  const [newProfile, setNewProfile] = useState(EMPTY_PROFILE);
  const [editing, setEditing] = useState<{ id: number; profile: Profile } | null>(null);

  function setPage(next: number) {
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev);
        if (next > 1) p.set("page", String(next));
        else p.delete("page");
        return p;
      },
      { replace: true },
    );
  }

  // Arama kutusu yazmayı bırakınca adrese yazılır; arama değişince ilk sayfaya dönülür.
  useEffect(() => {
    if (q === urlQ) return;
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev);
        if (q) p.set("q", q);
        else p.delete("q");
        p.delete("page");
        return p;
      },
      { replace: true },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  useEffect(() => {
    let active = true;
    setLoadError(null);
    api
      .GET("/api/v1/students", { params: { query: { q: urlQ || undefined, page, size: PAGE_SIZE } } })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setLoadError(e));
    return () => {
      active = false;
    };
  }, [urlQ, page, reloadKey]);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMsg(null);
    try {
      const text = await action();
      setReloadKey((k) => k + 1);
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
      const s = unwrap(
        await api.POST("/api/v1/students", {
          body: { email: account.email.trim(), password: account.password, ...profileBody(newProfile) },
        }),
      );
      setShowCreate(false);
      setAccount({ email: "", password: "" });
      setNewProfile(EMPTY_PROFILE);
      return t("systemAdmin.students.created", { name: s.full_name, email: s.email });
    });
  };

  const save = (e: FormEvent) => {
    e.preventDefault();
    if (!editing) return;
    void run(async () => {
      const s = unwrap(
        await api.PATCH("/api/v1/students/{student_id}", {
          params: { path: { student_id: editing.id } },
          body: profileBody(editing.profile),
        }),
      );
      setEditing(null);
      return t("systemAdmin.students.updated", { name: s.full_name });
    });
  };

  const remove = (s: Student) => {
    if (!window.confirm(t("systemAdmin.students.deleteConfirm", { name: s.full_name, email: s.email }))) return;
    void run(async () => {
      unwrap(await api.DELETE("/api/v1/students/{student_id}", { params: { path: { student_id: s.id } } }));
      // Son sayfadaki tek kayıt silinince bir önceki sayfaya geç
      if (data && data.items.length === 1 && page > 1) setPage(page - 1);
      return t("systemAdmin.students.deleted", { name: s.full_name });
    });
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <div className="page-heading">
        <h1>{t("pages.systemAdminStudents")}</h1>
        {!showCreate && (
          <button type="button" className="btn btn--primary" onClick={() => setShowCreate(true)}>
            {t("systemAdmin.students.add")}
          </button>
        )}
      </div>
      <SystemAdminNav />

      {msg && (
        <p className={`alert alert--${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          {msg.text}
        </p>
      )}

      {showCreate && (
        <section className="panel">
          <h2>{t("systemAdmin.students.add")}</h2>
          <form className="form admin-form" onSubmit={create}>
            <fieldset className="admin-form__group">
              <legend>{t("systemAdmin.students.account")}</legend>
              <p className="field-hint">{t("systemAdmin.students.accountHint")}</p>
              <label className="field">
                <span>{t("auth.email")}</span>
                <input
                  type="email"
                  required
                  autoComplete="off"
                  value={account.email}
                  onChange={(e) => setAccount((a) => ({ ...a, email: e.target.value }))}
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
                  value={account.password}
                  onChange={(e) => setAccount((a) => ({ ...a, password: e.target.value }))}
                />
              </label>
            </fieldset>
            <ProfileFields value={newProfile} onChange={setNewProfile} />
            <div className="admin-item__actions">
              <button type="submit" className="btn btn--primary" disabled={busy}>
                {t("systemAdmin.students.create")}
              </button>
              <button
                type="button"
                className="btn btn--ghost"
                onClick={() => {
                  setShowCreate(false);
                  setAccount({ email: "", password: "" });
                  setNewProfile(EMPTY_PROFILE);
                }}
              >
                {t("common.cancel")}
              </button>
            </div>
          </form>
        </section>
      )}

      <form className="filter-bar" role="search" onSubmit={(e) => e.preventDefault()}>
        <label className="field filter-bar__search">
          <span className="visually-hidden">{t("systemAdmin.students.search")}</span>
          <input
            type="search"
            placeholder={t("systemAdmin.students.search")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </form>

      {loadError ? (
        <p className="alert alert--error" role="alert">
          {errorText(loadError)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState
          title={urlQ ? t("systemAdmin.students.noResults") : t("systemAdmin.students.empty")}
        />
      ) : (
        <>
          <p className="result-count" role="status">
            {t("systemAdmin.students.count", { count: data.total })}
          </p>
          <ul className="admin-list">
            {data.items.map((s) =>
              editing?.id === s.id ? (
                <li key={s.id} className="admin-item">
                  <form
                    className="form admin-form admin-item__form"
                    onSubmit={save}
                    aria-label={t("systemAdmin.students.editLabel", { name: s.full_name })}
                  >
                    <p className="student-row__email">{s.email}</p>
                    <ProfileFields
                      value={editing.profile}
                      onChange={(profile) => setEditing({ id: s.id, profile })}
                    />
                    <div className="admin-item__actions">
                      <button type="submit" className="btn btn--primary" disabled={busy}>
                        {t("profile.save")}
                      </button>
                      <button type="button" className="btn btn--ghost" onClick={() => setEditing(null)}>
                        {t("common.cancel")}
                      </button>
                    </div>
                  </form>
                </li>
              ) : (
                <li key={s.id} className="admin-item">
                  <div className="student-row">
                    <span className="admin-item__title">
                      {s.full_name}{" "}
                      {s.role !== "student" && (
                        <span className="badge badge--pending">{t(`systemAdmin.students.role.${s.role}`, s.role)}</span>
                      )}
                    </span>
                    <span className="student-row__email">{s.email}</span>
                    <span className="club-card__meta">
                      {[
                        s.student_id,
                        s.department,
                        s.faculty,
                        s.grade ? t("systemAdmin.students.year", { grade: s.grade }) : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </div>
                  <div className="admin-item__actions">
                    <button
                      type="button"
                      className="btn btn--ghost"
                      disabled={busy}
                      aria-label={t("systemAdmin.students.editLabel", { name: s.full_name })}
                      onClick={() => {
                        setMsg(null);
                        setEditing({ id: s.id, profile: toProfile(s) });
                      }}
                    >
                      {t("systemAdmin.students.edit")}
                    </button>
                    {/* Yönetici ve admin hesapları buradan silinmez (backend 409 not_student) */}
                    {s.role === "student" && (
                      <button
                        type="button"
                        className="btn btn--danger"
                        disabled={busy}
                        aria-label={t("systemAdmin.students.deleteLabel", { name: s.full_name })}
                        onClick={() => remove(s)}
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
    </section>
  );
}
