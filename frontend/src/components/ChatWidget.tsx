import { useEffect, useRef, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, unwrap } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { useApiError } from "../hooks/useApiError";
import "./ChatWidget.css";

const MAX_LEN = 500;
type Line = { id: number; from: "me" | "bot"; text: string };

/** Ziyaretçi CSRF jetonu (yalnız bellekte; süresi bitince yeniden alınır). Oturumlu kullanıcıda kullanılmaz. */
let visitorToken: { value: string; until: number } | null = null;
async function visitorCsrf(force = false): Promise<string> {
  if (!force && visitorToken && visitorToken.until > Date.now()) return visitorToken.value;
  const r = unwrap(await api.POST("/api/v1/chat/csrf"));
  visitorToken = { value: r.csrf_token, until: Date.now() + (r.expires_in - 30) * 1000 };
  return visitorToken.value;
}

/**
 * Sohbet asistanı (M15, ADR-014): sağ altta açılır pencere. Yalnız herkese açık kulüp/etkinlik/duyuru
 * bilgisiyle yanıt verir; konuşma kaydedilmez (sayfa yenilenince silinir). Anahtar tanımlı değilse
 * backend 503 döner ve "şu anda kullanılamıyor" gösterilir.
 */
export default function ChatWidget() {
  const { t } = useTranslation();
  const { user } = useAuth();
  const errorText = useApiError();
  const [open, setOpen] = useState(false);
  const [lines, setLines] = useState<Line[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const listRef = useRef<HTMLOListElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const nextId = useRef(1);

  useEffect(() => {
    if (open) inputRef.current?.focus();
  }, [open]);
  useEffect(() => {
    listRef.current?.lastElementChild?.scrollIntoView?.({ block: "end" });
  }, [lines, busy]);

  const close = () => {
    setOpen(false);
    toggleRef.current?.focus();
  };

  async function ask(message: string, retried = false): Promise<string> {
    const headers = user ? undefined : { "X-CSRF-Token": await visitorCsrf(retried) };
    try {
      return unwrap(await api.POST("/api/v1/chat", { body: { message }, headers })).reply;
    } catch (e) {
      // Ziyaretçi jetonu süresi dolmuşsa bir kez yenileyip tekrar dene
      if (!user && !retried && e instanceof ApiError && e.code === "csrf_failed") return ask(message, true);
      throw e;
    }
  }

  const send = async (e: FormEvent) => {
    e.preventDefault();
    const message = text.trim();
    if (!message || busy) return;
    setBusy(true);
    setError(null);
    setLines((l) => [...l, { id: nextId.current++, from: "me", text: message }]);
    setText("");
    try {
      const reply = await ask(message);
      setLines((l) => [...l, { id: nextId.current++, from: "bot", text: reply }]);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 503 ? t("chat.unavailable") : errorText(err));
      setText(message);
      setLines((l) => l.slice(0, -1));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="chat">
      {open && (
        <section
          className="chat__panel"
          role="dialog"
          aria-labelledby="chat-title"
          onKeyDown={(e) => e.key === "Escape" && close()}
        >
          <header className="chat__head">
            <h2 id="chat-title">{t("chat.title")}</h2>
            <button type="button" className="chat__close" onClick={close} aria-label={t("chat.close")}>
              ×
            </button>
          </header>
          <p className="chat__notice">{t("chat.notice")}</p>
          <ol className="chat__log" ref={listRef} aria-live="polite">
            {lines.length === 0 && <li className="chat__line chat__line--bot">{t("chat.hello")}</li>}
            {lines.map((l) => (
              <li key={l.id} className={`chat__line chat__line--${l.from}`}>
                <span className="visually-hidden">{l.from === "me" ? t("chat.you") : t("chat.bot")}: </span>
                {l.text}
              </li>
            ))}
            {busy && (
              <li className="chat__line chat__line--bot chat__typing" role="status">
                {t("chat.thinking")}
              </li>
            )}
          </ol>
          {error && (
            <p className="alert alert--error chat__error" role="alert">
              {error}
            </p>
          )}
          <form className="chat__form" onSubmit={(e) => void send(e)}>
            <label className="visually-hidden" htmlFor="chat-input">
              {t("chat.label")}
            </label>
            <textarea
              id="chat-input"
              ref={inputRef}
              rows={2}
              maxLength={MAX_LEN}
              value={text}
              placeholder={t("chat.placeholder")}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  e.currentTarget.form?.requestSubmit();
                }
              }}
            />
            <div className="chat__row">
              <small aria-live="polite">{t("messages.count", { n: text.length, max: MAX_LEN })}</small>
              <button type="submit" className="btn btn--primary" disabled={busy || !text.trim()}>
                {t("chat.send")}
              </button>
            </div>
          </form>
        </section>
      )}
      <button
        ref={toggleRef}
        type="button"
        className="chat__toggle"
        aria-expanded={open}
        aria-label={t("chat.open")}
        onClick={() => (open ? close() : setOpen(true))}
      >
        <svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true">
          <path
            fill="currentColor"
            d="M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Zm3 6.5a1.5 1.5 0 1 0 0 .01Zm5 0a1.5 1.5 0 1 0 0 .01Zm5 0a1.5 1.5 0 1 0 0 .01Z"
          />
        </svg>
      </button>
    </div>
  );
}
