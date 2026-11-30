import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import EmptyState from "../../components/EmptyState";
import Pager from "../../components/Pager";
import { useApiError } from "../../hooks/useApiError";
import { useDebounced } from "../../hooks/useDebounced";
import { COMPETITIONS, type Competition } from "./teams";
import "./Teams.css";

const PAGE_SIZE = 20;

/** Proje ekipleri ilan listesi (M16): yarışma, aranan rol ve durum filtreleri. */
export default function TeamListPage() {
  const { t } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const competitionParam = params.get("competition") ?? "";
  const competition = (COMPETITIONS as readonly string[]).includes(competitionParam)
    ? (competitionParam as Competition)
    : "";
  const status = params.get("status") === "all" ? "" : "open";
  const page = Math.max(1, Number(params.get("page")) || 1);
  const urlRole = params.get("role") ?? "";
  const [role, setRole] = useState(urlRole);
  const debouncedRole = useDebounced(role.trim());

  const [data, setData] = useState<Schemas["TeamPage"] | null>(null);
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
    if (debouncedRole !== urlRole) update({ role: debouncedRole || null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [debouncedRole]);

  useEffect(() => {
    let active = true;
    setError(null);
    api
      .GET("/api/v1/teams", {
        params: {
          query: {
            competition: competition || undefined,
            role: urlRole || undefined,
            status: status || undefined,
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
  }, [competition, urlRole, status, page]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const hasFilters = Boolean(competition || urlRole || !status);

  return (
    <section>
      <div className="page-heading">
        <h1>{t("pages.teams")}</h1>
        <Link
          to={user ? "/teams/new" : "/login"}
          state={user ? undefined : { from: "/teams/new" }}
          className="btn btn--primary"
        >
          {t("teams.create")}
        </Link>
      </div>
      <p className="field-hint">{t("teams.intro")}</p>

      <form className="filter-bar" role="search" onSubmit={(e) => e.preventDefault()}>
        <label className="field filter-bar__search">
          <span className="visually-hidden">{t("teams.roleSearch")}</span>
          <input
            type="search"
            placeholder={t("teams.roleSearch")}
            value={role}
            onChange={(e) => setRole(e.target.value)}
          />
        </label>
        <label className="field">
          <span className="visually-hidden">{t("teams.competition")}</span>
          <select
            value={competition}
            onChange={(e) => update({ competition: e.target.value || null })}
          >
            <option value="">{t("teams.allCompetitions")}</option>
            {COMPETITIONS.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={!status}
            onChange={(e) => update({ status: e.target.checked ? "all" : null })}
          />
          {t("teams.includeClosed")}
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
          title={hasFilters ? t("teams.noResults") : t("teams.empty")}
          action={
            <Link
              to={user ? "/teams/new" : "/login"}
              state={user ? undefined : { from: "/teams/new" }}
              className="btn btn--primary"
            >
              {t("teams.create")}
            </Link>
          }
        />
      ) : (
        <>
          <div className="card-grid">
            {data.items.map((team) => (
              <TeamCard key={team.id} team={team} />
            ))}
          </div>
          <Pager page={page} totalPages={totalPages} onChange={(n) => update({ page: String(n) })} />
        </>
      )}
    </section>
  );
}

function TeamCard({ team }: { team: Schemas["TeamOut"] }) {
  const { t } = useTranslation();
  return (
    <article className="card team-card">
      <Link to={`/teams/${team.id}`} className="team-card__link">
        <p className="club-card__meta">
          <span className="tag">{team.competition}</span>
          <span className={`badge ${team.status === "open" ? "badge--registered" : "badge--ended"}`}>
            {t(`teams.status.${team.status}`, team.status)}
          </span>
        </p>
        <h2 className="team-card__title">{team.title}</h2>
        {team.needed_roles.length > 0 && (
          <ul className="role-list" aria-label={t("teams.neededRoles")}>
            {team.needed_roles.map((r) => (
              <li key={r} className="role">
                {r}
              </li>
            ))}
          </ul>
        )}
        <p className="team-card__meta">
          {t("teams.spots", { accepted: team.accepted_count, needed: team.needed_count })} ·{" "}
          {team.owner_name}
        </p>
      </Link>
    </article>
  );
}
