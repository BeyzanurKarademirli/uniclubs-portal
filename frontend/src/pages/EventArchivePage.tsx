import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import EmptyState from "../components/EmptyState";
import EventCard from "../components/EventCard";
import Pager from "../components/Pager";
import { useApiError } from "../hooks/useApiError";

const PAGE_SIZE = 20;
type EventPage = { items: Schemas["EventOut"][]; total: number };

/** Geçmiş etkinlikler arşivi (M19): puanlarıyla birlikte, herkese açık. */
export default function EventArchivePage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [data, setData] = useState<EventPage | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    api
      .GET("/api/v1/events/archive", { params: { query: { page, size: PAGE_SIZE } } })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [page]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <div className="page-heading">
        <h1>{t("pages.eventArchive")}</h1>
        <Link to="/events">{t("events.backToEvents")}</Link>
      </div>
      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState title={t("events.empty.past")} />
      ) : (
        <>
          <div className="card-grid">
            {data.items.map((e) => (
              <EventCard key={e.id} event={e} />
            ))}
          </div>
          <Pager
            page={page}
            totalPages={totalPages}
            onChange={(n) => setParams({ page: String(n) }, { replace: true })}
          />
        </>
      )}
    </section>
  );
}
