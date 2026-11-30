import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../api/client";
import AnnouncementCard from "../components/AnnouncementCard";
import EmptyState from "../components/EmptyState";
import Pager from "../components/Pager";
import { useApiError } from "../hooks/useApiError";
import "./home/Home.css";

const PAGE_SIZE = 10;
const TYPES = ["school", "general", "club", "core_team"] as const;
type Type = (typeof TYPES)[number];

/** Duyurular (M12): tür sekmeleri, sayfalama. Yalnızca yayınlanmış duyurular (backend süzer). */
export default function AnnouncementsPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const typeParam = params.get("type");
  const type = (TYPES as readonly string[]).includes(typeParam ?? "") ? (typeParam as Type) : null;
  const page = Math.max(1, Number(params.get("page")) || 1);

  const [data, setData] = useState<Schemas["AnnouncementPage"] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [clubNames, setClubNames] = useState<Record<number, string>>({});

  useEffect(() => {
    let active = true;
    setError(null);
    api
      .GET("/api/v1/announcements", {
        params: { query: { type: type ?? undefined, page, size: PAGE_SIZE } },
      })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [type, page]);

  // Kulüp adları tek istekle (kulüp listesi) çözülür
  useEffect(() => {
    api
      .GET("/api/v1/clubs", { params: { query: { size: 100 } } })
      .then((r) => setClubNames(Object.fromEntries(unwrap(r).items.map((c) => [c.id, c.name]))))
      .catch(() => setClubNames({}));
  }, []);

  // Ana sayfa slaytından gelindiyse (#announcement-N) duyurular yüklenince o karta kaydırılır.
  // Uygulama içi geçişte tarayıcı # hedefine kendisi kaydırmaz.
  const { hash } = useLocation();
  const [highlight, setHighlight] = useState<string | null>(null);
  useEffect(() => {
    if (!data || !hash) return;
    const id = decodeURIComponent(hash.slice(1));
    const el = document.getElementById(id);
    if (!el) return;
    el.scrollIntoView?.({ block: "start" });
    el.focus({ preventScroll: true });
    setHighlight(id);
  }, [data, hash]);

  const setFilter = (next: Type | null) => setParams(next ? { type: next } : {}, { replace: true });
  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <section>
      <h1>{t("pages.announcements")}</h1>
      <div className="tabs tabs--scroll" role="tablist" aria-label={t("announcements.filter")}>
        {[null, ...TYPES].map((tp) => (
          <button
            key={tp ?? "all"}
            type="button"
            role="tab"
            aria-selected={type === tp}
            className={`tabs__tab${type === tp ? " tabs__tab--active" : ""}`}
            onClick={() => setFilter(tp)}
          >
            {tp ? t(`announcements.types.${tp}`) : t("announcements.all")}
          </button>
        ))}
      </div>
      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : data.items.length === 0 ? (
        <EmptyState title={t("announcements.empty")} />
      ) : (
        <>
          <div className="ann-list">
            {data.items.map((a) => (
              <AnnouncementCard
                key={a.id}
                ann={a}
                clubName={a.club_id != null ? clubNames[a.club_id] : undefined}
                highlighted={highlight === `announcement-${a.id}`}
              />
            ))}
          </div>
          <Pager
            page={page}
            totalPages={totalPages}
            onChange={(n) =>
              setParams({ ...(type ? { type } : {}), page: String(n) }, { replace: true })
            }
          />
        </>
      )}
    </section>
  );
}
