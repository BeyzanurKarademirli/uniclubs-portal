import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import EmptyState from "../components/EmptyState";
import EventCard from "../components/EventCard";
import Pager from "../components/Pager";
import { useApiError } from "../hooks/useApiError";
import { useDebounced } from "../hooks/useDebounced";

const PAGE_SIZE = 20;
type EventPage = { items: Schemas["EventOut"][]; total: number };

/** Etkinlik listesi (M06): yaklaşan ve devam eden etkinlikler, ada göre arama. */
export default function EventListPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") === "ongoing" ? "ongoing" : "upcoming";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const urlQ = params.get("q") ?? "";
  const [search, setSearch] = useState(urlQ);
  const q = useDebounced(search.trim());

  const [data, setData] = useState<EventPage | null>(null);
  const [error, setError] = useState<unknown>(null);

  function update(changes: Record<string, string | null>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        if (!("page" in changes)) next.delete("page");
        return next;
      },
      { replace: true },
    );
  }

  useEffect(() => {
    if (q !== urlQ) update({ q: q || null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  useEffect(() => {
    let active = true;
    setError(null);
    api
      .GET("/api/v1/events", {
        params: { query: { status, q: urlQ || undefined, page, size: PAGE_SIZE } },
      })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [status, urlQ, page]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <div className="page-heading">
        <h1>{t("pages.events")}</h1>
        <Link to="/events/archive">{t("events.archiveLink")}</Link>
      </div>

      <div className="tabs" role="tablist" aria-label={t("events.statusFilter")}>
        {(["upcoming", "ongoing"] as const).map((s) => (
          <button
            key={s}
            type="button"
            role="tab"
            aria-selected={status === s}
            className={`tabs__tab${status === s ? " tabs__tab--active" : ""}`}
            onClick={() => update({ status: s === "upcoming" ? null : s })}
          >
            {t(`events.tabs.${s}`)}
          </button>
        ))}
      </div>

      <form className="filter-bar" role="search" onSubmit={(e) => e.preventDefault()}>
        <label className="field filter-bar__search">
          <span className="visually-hidden">{t("events.search")}</span>
          <input
            type="search"
            placeholder={t("events.search")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </form>

      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState
          title={urlQ ? t("events.noResults") : t(`events.empty.${status}`)}
          action={
            urlQ ? (
              <button
                type="button"
                className="btn btn--ghost"
                onClick={() => {
                  setSearch("");
                  update({ q: null });
                }}
              >
                {t("clubs.clearFilters")}
              </button>
            ) : undefined
          }
        />
      ) : (
        <>
          <p className="result-count" role="status">
            {t("events.count", { count: data.total })}
          </p>
          <div className="card-grid">
            {data.items.map((e) => (
              <EventCard key={e.id} event={e} />
            ))}
          </div>
          <Pager page={page} totalPages={totalPages} onChange={(n) => update({ page: String(n) })} />
        </>
      )}
    </section>
  );
}
