import { useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../api/client";
import { useApiError } from "../hooks/useApiError";

type Result = { kind: "valid"; data: Schemas["VerifyOut"] } | { kind: "invalid" } | null;

/** Herkese açık sertifika doğrulama (M10, FR-22): kod girişi ve sonuç kartı. */
export default function CertificateVerifyPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const navigate = useNavigate();
  const code = useParams().code ?? "";
  const [input, setInput] = useState(code);
  const [result, setResult] = useState<Result>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setInput(code);
    setResult(null);
    setError(null);
    if (!code) return;
    let active = true;
    setLoading(true);
    api
      .GET("/api/v1/certificates/verify/{code}", { params: { path: { code } } })
      .then((r) => active && setResult({ kind: "valid", data: unwrap(r) }))
      .catch((e) => {
        if (!active) return;
        if (e instanceof ApiError && e.status === 404) setResult({ kind: "invalid" });
        else setError(errorText(e));
      })
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code]);

  function submit(e: FormEvent) {
    e.preventDefault();
    const c = input.trim();
    if (c) navigate(`/certificates/verify/${encodeURIComponent(c)}`);
  }

  return (
    <section className="auth-card">
      <h1>{t("pages.certificateVerify")}</h1>
      <p className="field-hint">{t("certificates.verifyIntro")}</p>
      <form className="form form--inline" onSubmit={submit}>
        <label className="field filter-bar__search">
          <span>{t("certificates.code")}</span>
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            autoComplete="off"
            spellCheck={false}
            required
          />
        </label>
        <button type="submit" className="btn btn--primary">
          {t("certificates.verify")}
        </button>
      </form>

      <div aria-live="polite">
        {loading && <p role="status">{t("common.loading")}</p>}
        {error && <p className="alert alert--error">{error}</p>}
        {result?.kind === "valid" && (
          <div className="card verify-result verify-result--valid">
            <p className="verify-result__status">✓ {t("certificates.valid")}</p>
            <dl className="facts">
              <div>
                <dt>{t("certificates.holder")}</dt>
                <dd>{result.data.full_name}</dd>
              </div>
              <div>
                <dt>{t("certificates.event")}</dt>
                <dd>{result.data.event_title}</dd>
              </div>
              <div>
                <dt>{t("eventDetail.date")}</dt>
                <dd>{result.data.event_date}</dd>
              </div>
            </dl>
          </div>
        )}
        {result?.kind === "invalid" && (
          <div className="card verify-result verify-result--invalid">
            <p className="verify-result__status">✗ {t("certificates.invalid")}</p>
            <p className="field-hint">{t("certificates.invalidText")}</p>
          </div>
        )}
      </div>
    </section>
  );
}
