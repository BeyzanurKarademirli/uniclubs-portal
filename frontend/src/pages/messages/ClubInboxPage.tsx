import { useCallback, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { formatDateTime } from "../../utils/format";
import ClubAdminShell from "../clubAdmin/ClubAdminShell";
import { MessageBubble, MessageComposer } from "./MessageParts";

const PAGE_SIZE = 20;

/** Kulüp gelen kutusu (M13.1): okunmamış sayısı, konuşma, yanıt, öğrencinin mesajını şikâyet. */
export default function ClubInboxPage() {
  const { t } = useTranslation();
  const [params] = useSearchParams();
  const threadId = Number(params.get("t")) || 0;
  return (
    <ClubAdminShell title={t("pages.clubAdminMessages")}>
      {() => (threadId ? <InboxThread id={threadId} /> : <InboxList />)}
    </ClubAdminShell>
  );
}

function InboxList() {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Schemas["MessagePage"] | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    api
      .GET("/api/v1/messages", { params: { query: { scope: "inbox", page, size: PAGE_SIZE } } })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [page]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  if (error)
    return (
      <p className="alert alert--error" role="alert">
        {errorText(error)}
      </p>
    );
  if (!data) return <p role="status">{t("common.loading")}</p>;
  return (
    <section className="panel">
      <h2>
        {t("messages.inbox")}
        {data.unread > 0 && <span className="msg-unread">{t("messages.unread", { count: data.unread })}</span>}
      </h2>
      {data.items.length === 0 ? (
        <EmptyState title={t("messages.emptyInbox")} />
      ) : (
        <>
          <ul className="admin-list">
            {data.items.map((m) => (
              <li key={m.id} className={`admin-item admin-item--compact thread-row${m.is_read ? "" : " thread-row--unread"}`}>
                <Link to={`/club-admin/messages?t=${m.id}`} className="thread-row__link">
                  <span className="admin-item__title">
                    {!m.is_read && <span className="msg-dot" aria-label={t("messages.unreadOne")} />}
                    {m.sender_name}
                  </span>
                  <span className="thread-row__preview">{m.is_hidden ? t("messages.hidden") : m.content}</span>
                  <span className="club-row__meta">{formatDateTime(m.sent_at, i18n.language)}</span>
                </Link>
              </li>
            ))}
          </ul>
          <Pager page={page} totalPages={totalPages} onChange={setPage} />
        </>
      )}
    </section>
  );
}

function InboxThread({ id }: { id: number }) {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [data, setData] = useState<Schemas["MessagePage"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    const page = unwrap(
      await api.GET("/api/v1/messages", { params: { query: { scope: "inbox", thread_id: id, size: 100 } } }),
    );
    setData(page);
    return page;
  }, [id]);

  useEffect(() => {
    let active = true;
    setError(null);
    load()
      .then((page) => {
        // Açılınca okundu say (tekrarlanabilir); hata olursa ekranı bozmasın
        if (active && page.thread && !page.thread.is_read)
          void api.PATCH("/api/v1/messages/{message_id}/read", { params: { path: { message_id: id } } });
      })
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [id, load]);

  const reply = async (content: string) => {
    unwrap(await api.POST("/api/v1/messages/{message_id}/reply", { params: { path: { message_id: id } }, body: { content } }));
    setNote(t("messages.replied"));
    await load();
  };

  const root = data?.thread;
  return (
    <>
      <Link to="/club-admin/messages" className="back-link">
        ← {t("messages.backInbox")}
      </Link>
      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data || !root ? (
        <p role="status">{t("common.loading")}</p>
      ) : (
        <section className="panel">
          <h2>{t("messages.conversationFrom", { name: root.sender_name })}</h2>
          <ul className="msg-thread">
            <MessageBubble m={root} mine={false} canReport />
            {data.items.map((m) => (
              <MessageBubble key={m.id} m={m} mine canReport={false} />
            ))}
          </ul>
          {note && (
            <p className="alert alert--success" role="status">
              {note}
            </p>
          )}
          <MessageComposer label={t("messages.yourReply")} submitText={t("messages.sendReply")} onSend={reply} />
        </section>
      )}
    </>
  );
}
