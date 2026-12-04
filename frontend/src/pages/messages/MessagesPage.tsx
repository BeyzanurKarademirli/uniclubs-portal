import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { formatDateTime } from "../../utils/format";
import { MessageBubble, MessageComposer, type Message } from "./MessageParts";

const PAGE_SIZE = 20;

/** Kulüp adları (mesajda yalnız kulüp kimliği gelir). Herkese açık, etkin kulüpler. */
function useClubs() {
  const [clubs, setClubs] = useState<Schemas["ClubOut"][]>([]);
  useEffect(() => {
    api
      .GET("/api/v1/clubs", { params: { query: { size: 100 } } })
      .then((r) => setClubs(unwrap(r).items))
      .catch(() => setClubs([]));
  }, []);
  return clubs;
}

/**
 * Öğrencinin mesajları (M13.1): kulübe yeni mesaj, gönderdiği konuşmalar ve konuşma ayrıntısı
 * (kulübün yanıtları + "Şikâyet et"). Bildirim bağlantısı /messages?t={konuşma}.
 */
export default function MessagesPage() {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const threadId = Number(params.get("t")) || 0;
  const clubs = useClubs();
  const names = Object.fromEntries(clubs.map((c) => [c.id, c.name])) as Record<number, string>;
  return (
    <section className="messages-page">
      <h1>{t("pages.messages")}</h1>
      {threadId ? <StudentThread id={threadId} names={names} /> : <StudentInbox clubs={clubs} names={names} />}
    </section>
  );
}

function StudentInbox({ clubs, names }: { clubs: Schemas["ClubOut"][]; names: Record<number, string> }) {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const [clubId, setClubId] = useState(params.get("club") ?? "");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Schemas["MessagePage"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [sent, setSent] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(unwrap(await api.GET("/api/v1/messages", { params: { query: { scope: "sent", page, size: PAGE_SIZE } } })));
      setError(null);
    } catch (e) {
      setError(e);
    }
  }, [page]);
  useEffect(() => {
    void load();
  }, [load]);

  const send = async (content: string) => {
    const m = unwrap(
      await api.POST("/api/v1/clubs/{club_id}/messages", {
        params: { path: { club_id: Number(clubId) } },
        body: { content },
      }),
    );
    setSent(t("messages.sent", { club: names[m.receiver_club_id] ?? "" }));
    if (params.get("club")) setParams({}, { replace: true });
    setPage(1);
    await load();
  };

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <>
      <section className="panel">
        <h2>{t("messages.new")}</h2>
        <p className="field-hint">{t("messages.newHint")}</p>
        {sent && (
          <p className="alert alert--success" role="status">
            {sent}
          </p>
        )}
        <label className="field msg-club">
          <span>{t("messages.club")}</span>
          <select value={clubId} onChange={(e) => setClubId(e.target.value)} required>
            <option value="">{t("messages.chooseClub")}</option>
            {clubs.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <MessageComposer
          label={t("messages.yourMessage")}
          submitText={t("messages.send")}
          onSend={send}
          disabled={!clubId}
        />
      </section>

      <section className="panel">
        <h2>{t("messages.mine")}</h2>
        {error ? (
          <p className="alert alert--error" role="alert">
            {errorText(error)}
          </p>
        ) : !data ? (
          <p role="status">{t("common.loading")}</p>
        ) : data.items.length === 0 ? (
          <EmptyState title={t("messages.emptySent")} />
        ) : (
          <>
            <ul className="admin-list">
              {data.items.map((m) => (
                <li key={m.id} className="admin-item admin-item--compact thread-row">
                  <Link to={`/messages?t=${m.id}`} className="thread-row__link">
                    <span className="admin-item__title">{names[m.receiver_club_id] ?? t("messages.club")}</span>
                    <span className="thread-row__preview">
                      {m.is_hidden ? t("messages.hidden") : m.content}
                    </span>
                    <span className="club-row__meta">
                      {formatDateTime(m.sent_at, i18n.language)}
                      {m.is_read && <> · {t("messages.seen")}</>}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            <Pager page={page} totalPages={totalPages} onChange={setPage} />
          </>
        )}
      </section>
    </>
  );
}

function StudentThread({ id, names }: { id: number; names: Record<number, string> }) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [data, setData] = useState<Schemas["MessagePage"] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    setData(null);
    setError(null);
    api
      .GET("/api/v1/messages", { params: { query: { scope: "sent", thread_id: id, size: 100 } } })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [id]);

  const root: Message | null | undefined = data?.thread;
  return (
    <>
      <Link to="/messages" className="back-link">
        ← {t("messages.back")}
      </Link>
      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data || !root ? (
        <p role="status">{t("common.loading")}</p>
      ) : (
        <section className="panel">
          <h2>{t("messages.conversationWith", { club: names[root.receiver_club_id] ?? "" })}</h2>
          <ul className="msg-thread">
            <MessageBubble m={root} mine canReport={false} />
            {data.items.map((m) => (
              <MessageBubble key={m.id} m={m} mine={false} canReport />
            ))}
          </ul>
          {data.items.length === 0 && <p className="field-hint">{t("messages.noReplyYet")}</p>}
          <p className="field-hint">{t("messages.replyHint")}</p>
        </section>
      )}
    </>
  );
}
