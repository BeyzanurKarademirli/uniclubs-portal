import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import ClubCard from "../components/ClubCard";
import EmptyState from "../components/EmptyState";
import { useApiError } from "../hooks/useApiError";
import { useDebounced } from "../hooks/useDebounced";

const PAGE_SIZE = 20;

type Page = Schemas["Page"];

/**
 * Kulüp listesi (M02, FR-04/FR-05): ad, kategori ve üye alımı filtreleri birlikte çalışır.
 * Filtreler adres çubuğunda tutulur; geri tuşu ve paylaşılan bağlantı aynı sonucu verir.
 */
export default function ClubListPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();

  const category = params.get("category") ?? "";
  const recruiting = params.get("recruiting") === "1";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const [search, setSearch] = useState(params.get("q") ?? "");
  const q = useDebounced(search.trim());

  const [data, setData] = useState<Page | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [categories, setCategories] = useState<string[]>([]);

  function update(changes: Record<string, string | null>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        if (!("page" in changes)) next.delete("page"); // filtre değişince ilk sayfaya dön
        return next;
      },
      { replace: true },
    );
  }

  // Arama kutusu yazmayı bırakınca adrese yazılır
  useEffect(() => {
    if (q !== (params.get("q") ?? "")) update({ q: q || null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  // Backend'de kategori listesi ucu yok; mevcut kulüplerden çıkarılır.
  useEffect(() => {
    api
      .GET("/api/v1/clubs", { params: { query: { size: 100 } } })
      .then((r) => {
        const names = unwrap(r).items.map((c) => c.category);
        setCategories([...new Set(names)].sort((a, b) => a.localeCompare(b)));
      })
      .catch(() => setCategories([]));
  }, []);

  const urlQ = params.get("q") ?? "";
  useEffect(() => {
    let active = true;
    setError(null);
    api
      .GET("/api/v1/clubs", {
        params: {
          query: {
            q: urlQ || undefined,
            category: category || undefined,
            is_recruiting: recruiting || undefined,
            page,
            size: PAGE_SIZE,
          },
        },
      })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [urlQ, category, recruiting, page]);

  const hasFilters = Boolean(urlQ || category || recruiting);
  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <h1>{t("pages.clubs")}</h1>

      <form className="filter-bar" role="search" onSubmit={(e) => e.preventDefault()}>
        <label className="field filter-bar__search">
          <span className="visually-hidden">{t("clubs.search")}</span>
          <input
            type="search"
            placeholder={t("clubs.search")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <label className="field">
          <span className="visually-hidden">{t("clubs.category")}</span>
          <select value={category} onChange={(e) => update({ category: e.target.value || null })}>
            <option value="">{t("clubs.allCategories")}</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={recruiting}
            onChange={(e) => update({ recruiting: e.target.checked ? "1" : null })}
          />
          {t("clubs.recruitingOnly")}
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
          title={hasFilters ? t("clubs.noResults") : t("clubs.empty")}
          action={
            hasFilters && (
              <button
                type="button"
                className="btn btn--ghost"
                onClick={() => {
                  setSearch("");
                  update({ q: null, category: null, recruiting: null });
                }}
              >
                {t("clubs.clearFilters")}
              </button>
            )
          }
        />
      ) : (
        <>
          <p className="result-count" role="status">
            {t("clubs.count", { count: data.total })}
          </p>
          <div className="card-grid">
            {data.items.map((c) => (
              <ClubCard key={c.id} club={c} />
            ))}
          </div>
          {totalPages > 1 && (
            <nav className="pager" aria-label={t("common.pagination")}>
              <button
                type="button"
                className="btn btn--ghost"
                disabled={page <= 1}
                onClick={() => update({ page: String(page - 1) })}
              >
                {t("common.previous")}
              </button>
              <span>{t("common.pageOf", { page, total: totalPages })}</span>
              <button
                type="button"
                className="btn btn--ghost"
                disabled={page >= totalPages}
                onClick={() => update({ page: String(page + 1) })}
              >
                {t("common.next")}
              </button>
            </nav>
          )}
        </>
      )}
    </section>
  );
}
