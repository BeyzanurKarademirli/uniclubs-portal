import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, unwrap, type Schemas } from "../../api/client";
import { useApiError } from "../../hooks/useApiError";
import { formatDateTime } from "../../utils/format";
import "./Messages.css";

export type Message = Schemas["MessageOut"];
export const MAX_LEN = 1000;

/** Hata metni: şikâyet tekrarı ve hız sınırı için mesaj bağlamına özel çeviri. */
export function useMessageError() {
  const { t } = useTranslation();
  const errorText = useApiError();
  return (e: unknown) =>
    e instanceof ApiError && e.code === "duplicate_request" ? t("messages.alreadyReported") : errorText(e);
}

/** Etiketli metin alanı + karakter sayacı + gönder. Hata olursa taslak korunur. */
export function MessageComposer({
  label,
  submitText,
  onSend,
  disabled = false,
}: {
  label: string;
  submitText: string;
  onSend: (content: string) => Promise<void>;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const errorText = useMessageError();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const trimmed = text.trim();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!trimmed || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSend(trimmed);
      setText("");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="form msg-composer" onSubmit={(e) => void submit(e)}>
      {error && (
        <p className="alert alert--error" role="alert">
          {error}
        </p>
      )}
      <label className="field">
        <span>{label}</span>
        <textarea
          rows={4}
          maxLength={MAX_LEN}
          required
          value={text}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          aria-describedby="msg-count"
        />
      </label>
      <div className="msg-composer__row">
        <small id="msg-count" className="msg-composer__count" aria-live="polite">
          {t("messages.count", { n: text.length, max: MAX_LEN })}
        </small>
        <button type="submit" className="btn btn--primary" disabled={busy || disabled || !trimmed}>
          {submitText}
        </button>
      </div>
    </form>
  );
}

/** Tek mesaj balonu. "mine": sağa yaslı; karşı tarafın mesajında "Şikâyet et". */
export function MessageBubble({ m, mine, canReport }: { m: Message; mine: boolean; canReport: boolean }) {
  const { t, i18n } = useTranslation();
  const errorText = useMessageError();
  const [reporting, setReporting] = useState(false);
  const [reason, setReason] = useState("");
  const [state, setState] = useState<{ kind: "error" | "success"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const report = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setState(null);
    try {
      unwrap(
        await api.POST("/api/v1/messages/{message_id}/report", {
          params: { path: { message_id: m.id } },
          body: { reason: reason.trim() },
        }),
      );
      setReporting(false);
      setState({ kind: "success", text: t("messages.reported") });
    } catch (err) {
      setState({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className={`msg${mine ? " msg--mine" : ""}`}>
      <div className="msg__bubble">
        <p className="msg__meta">
          <strong>{m.sender_name}</strong>
          <time dateTime={m.sent_at}>{formatDateTime(m.sent_at, i18n.language)}</time>
        </p>
        {m.is_hidden ? (
          <p className="msg__text msg__text--hidden">{t("messages.hidden")}</p>
        ) : (
          <p className="msg__text">{m.content}</p>
        )}
      </div>
      {canReport && !m.is_hidden && !mine && (
        <div className="msg__report">
          {state && (
            <p className={`alert alert--${state.kind}`} role={state.kind === "error" ? "alert" : "status"}>
              {state.text}
            </p>
          )}
          {reporting ? (
            <form className="form msg__report-form" onSubmit={(e) => void report(e)}>
              <label className="field">
                <span>
                  {t("messages.reportReason")} <small>({t("common.optional")})</small>
                </span>
                <textarea rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} />
              </label>
              <div className="admin-item__actions">
                <button type="submit" className="btn btn--danger" disabled={busy}>
                  {t("messages.sendReport")}
                </button>
                <button type="button" className="btn btn--ghost" onClick={() => setReporting(false)}>
                  {t("common.cancel")}
                </button>
              </div>
            </form>
          ) : (
            state?.kind !== "success" && (
              <button type="button" className="msg__report-link" onClick={() => setReporting(true)}>
                {t("messages.report")}
              </button>
            )
          )}
        </div>
      )}
    </li>
  );
}
