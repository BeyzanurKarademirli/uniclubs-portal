import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { api, unwrap, type Schemas } from "../api/client";
import { useApiError } from "../hooks/useApiError";
import { formatDate } from "../utils/format";
import StarInput from "./StarInput";
import Stars from "./Stars";

const PAGE_SIZE = 10;
type RatingList = Schemas["RatingList"];

/**
 * Bitmiş etkinliğin puanları (M11): ortalama, yorumlar ve katılımcı için puan formu.
 * Yorum sahibinin kimliği gösterilmez (KVKK, NFR-05). Tekrar gönderim puanı günceller (FR-23).
 */
export default function EventRatings({
  eventId,
  canRate,
  onRated,
}: {
  eventId: number;
  canRate: boolean;
  onRated?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [data, setData] = useState<RatingList | null>(null);
  const [size, setSize] = useState(PAGE_SIZE);
  const [score, setScore] = useState(0);
  const [comment, setComment] = useState("");
  const [rated, setRated] = useState(false);
  const [message, setMessage] = useState<{ kind: "error" | "success"; text: string } | null>(
    null,
  );
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await api.GET("/api/v1/events/{event_id}/ratings", {
        params: { path: { event_id: eventId }, query: { size } },
      });
      setData(unwrap(r));
    } catch {
      setData(null);
    }
  }, [eventId, size]);

  useEffect(() => {
    void load();
  }, [load]);

  // Daha önce puan verdiyse form mevcut puan ve yorumla açılır (FR-23: tek puan, güncellenir)
  useEffect(() => {
    if (!canRate) return;
    let active = true;
    api
      .GET("/api/v1/events/{event_id}/ratings/me", { params: { path: { event_id: eventId } } })
      .then((r) => {
        const mine = unwrap(r);
        if (active && mine?.score) {
          setScore(mine.score);
          setComment(mine.comment);
          setRated(true);
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [canRate, eventId]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (score < 1) {
      setMessage({ kind: "error", text: t("ratings.chooseScore") });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      unwrap(
        await api.POST("/api/v1/events/{event_id}/ratings", {
          params: { path: { event_id: eventId } },
          body: { score, comment: comment.trim() },
        }),
      );
      await load();
      setMessage({ kind: "success", text: rated ? t("ratings.updated") : t("ratings.thanks") });
      setRated(true);
      onRated?.();
    } catch (err) {
      setMessage({ kind: "error", text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }

  const comments = data?.items.filter((r) => r.comment.trim()) ?? [];

  return (
    <section className="panel" aria-labelledby="ratings-title">
      <h2 id="ratings-title">{t("ratings.title")}</h2>

      {data && data.count > 0 && data.average != null ? (
        <p className="ratings__summary">
          <Stars average={data.average} count={data.count} />
        </p>
      ) : (
        data && <p className="field-hint">{t("ratings.none")}</p>
      )}

      {canRate && (
        <form className="form rating-form" onSubmit={submit}>
          <StarInput
            value={score}
            onChange={setScore}
            legend={rated ? t("ratings.updateLegend") : t("ratings.legend")}
          />
          <label className="field">
            <span>
              {t("ratings.comment")} <small>({t("common.optional")})</small>
            </span>
            <textarea
              rows={3}
              maxLength={1000}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
          </label>
          {message && (
            <p
              className={`alert alert--${message.kind}`}
              role={message.kind === "error" ? "alert" : "status"}
            >
              {message.text}
            </p>
          )}
          <button type="submit" className="btn btn--primary" disabled={busy}>
            {rated ? t("ratings.update") : t("ratings.submit")}
          </button>
          <p className="field-hint">{t("ratings.onceHint")}</p>
        </form>
      )}

      {comments.length > 0 && (
        <ul className="comment-list">
          {comments.map((r, i) => (
            <li key={`${r.rated_at}-${i}`} className="comment">
              <Stars average={r.score} />
              <p className="comment__text">{r.comment}</p>
              <time className="comment__date" dateTime={r.rated_at}>
                {formatDate(r.rated_at, i18n.language)}
              </time>
            </li>
          ))}
        </ul>
      )}
      {data && data.total > data.items.length && (
        <button
          type="button"
          className="btn btn--ghost"
          onClick={() => setSize((s) => s + PAGE_SIZE)}
        >
          {t("ratings.more")}
        </button>
      )}
    </section>
  );
}
