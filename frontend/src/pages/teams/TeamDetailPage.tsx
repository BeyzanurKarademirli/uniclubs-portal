import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { api, ApiError, unwrap, type Schemas } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import EmptyState from "../../components/EmptyState";
import { useApiError } from "../../hooks/useApiError";
import { formatDate } from "../../utils/format";
import "./Teams.css";

type Team = Schemas["TeamOut"];
type JoinRequest = Schemas["JoinRequestOut"];
type Msg = { kind: "error" | "success"; text: string } | null;

/**
 * İlan detayı (M16): katılma isteği; ilan sahibi için istekleri onaylama/reddetme ve ilanı
 * kaldırma. İletişim e-postası ve üye listesi yalnızca ekibe görünür (FR-31, backend süzer).
 */
export default function TeamDetailPage() {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const { user } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const teamId = Number(useParams().id);

  const [team, setTeam] = useState<Team | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  // null: sahip değil / bilinmiyor; dizi: sahip ve istekler
  const [requests, setRequests] = useState<JoinRequest[] | null>(null);
  const [message, setMessage] = useState("");
  const [sent, setSent] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const [busy, setBusy] = useState(false);

  const path = { params: { path: { team_id: teamId } } };

  const load = useCallback(async () => {
    let loaded: Team;
    try {
      loaded = unwrap(await api.GET("/api/v1/teams/{team_id}", path));
      setTeam(loaded);
    } catch (e) {
      setLoadError(e);
      return;
    }
    // İstek listesi yalnızca ilan sahibine (is_owner yanıtta gelir)
    if (!user || !loaded.is_owner) return setRequests(null);
    try {
      const r = unwrap(
        await api.GET("/api/v1/teams/{team_id}/requests", {
          params: { path: { team_id: teamId }, query: { size: 100 } },
        }),
      );
      setRequests(r.items);
    } catch {
      setRequests(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [teamId, user]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMsg(null);
    let result: Msg;
    try {
      result = { kind: "success", text: await action() };
    } catch (e) {
      result = { kind: "error", text: errorText(e) };
    }
    await load();
    setMsg(result);
    setBusy(false);
  }

  const join = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      try {
        unwrap(
          await api.POST("/api/v1/teams/{team_id}/join", {
            ...path,
            body: { message: message.trim() },
          }),
        );
      } catch (err) {
        if (err instanceof ApiError && err.code === "duplicate_request") {
          setSent(true);
          return t("teams.alreadyRequested");
        }
        throw err;
      }
      setSent(true);
      return t("teams.requestSent");
    });
  };

  const decide = (r: JoinRequest, approve: boolean) =>
    run(async () => {
      const url = approve
        ? "/api/v1/teams/requests/{request_id}/approve"
        : "/api/v1/teams/requests/{request_id}/reject";
      unwrap(await api.POST(url, { params: { path: { request_id: r.id } } }));
      return approve
        ? t("teams.approved", { name: r.student_name })
        : t("teams.rejected", { name: r.student_name });
    });

  async function remove() {
    if (!window.confirm(t("teams.deleteConfirm"))) return;
    try {
      unwrap(await api.DELETE("/api/v1/teams/{team_id}", path));
      navigate("/teams", { replace: true });
    } catch (e) {
      setMsg({ kind: "error", text: errorText(e) });
    }
  }

  if (loadError) {
    const notFound = loadError instanceof ApiError && loadError.status === 404;
    return (
      <EmptyState
        title={notFound ? t("teams.notFound") : errorText(loadError)}
        action={
          <Link to="/teams" className="btn btn--primary">
            {t("teams.backToTeams")}
          </Link>
        }
      />
    );
  }
  if (!team) return <p role="status">{t("common.loading")}</p>;

  const isOwner = team.is_owner;
  const myRequest = team.my_request_status ?? null;
  const isMember = !isOwner && team.members !== null;
  const open = team.status === "open";
  const pending = requests?.filter((r) => r.status === "pending") ?? [];
  const decided = requests?.filter((r) => r.status !== "pending") ?? [];

  return (
    <article className="team-detail">
      <Link to="/teams" className="back-link">
        ← {t("teams.backToTeams")}
      </Link>
      <p className="club-card__meta">
        <span className="tag">{team.competition}</span>
        <span className={`badge ${open ? "badge--registered" : "badge--ended"}`}>
          {t(`teams.status.${team.status}`, team.status)}
        </span>
      </p>
      <h1>{team.title}</h1>
      <p className="field-hint">
        {t("teams.postedBy", { name: team.owner_name })} ·{" "}
        {formatDate(team.created_at, i18n.language)}
      </p>

      <dl className="facts">
        <div>
          <dt>{t("teams.spotsLabel")}</dt>
          <dd>{t("teams.spots", { accepted: team.accepted_count, needed: team.needed_count })}</dd>
        </div>
      </dl>

      {team.needed_roles.length > 0 && (
        <section className="panel">
          <h2>{t("teams.neededRoles")}</h2>
          <ul className="role-list">
            {team.needed_roles.map((r) => (
              <li key={r} className="role">
                {r}
              </li>
            ))}
          </ul>
        </section>
      )}

      {team.description && (
        <section className="panel">
          <h2>{t("teams.about")}</h2>
          <p className="club-detail__desc">{team.description}</p>
        </section>
      )}

      {msg && (
        <p className={`alert alert--${msg.kind}`} role={msg.kind === "error" ? "alert" : "status"}>
          {msg.text}
        </p>
      )}

      {(isOwner || isMember) && (
        <section className="panel">
          <h2>{t("teams.teamInfo")}</h2>
          {team.contact_email && (
            <p>
              {t("teams.contact")}: <a href={`mailto:${team.contact_email}`}>{team.contact_email}</a>
            </p>
          )}
          {team.members && team.members.length > 0 ? (
            <ul className="chip-list">
              {team.members.map((m) => (
                <li key={m} className="chip">
                  {m}
                </li>
              ))}
            </ul>
          ) : (
            <p className="field-hint">{t("teams.noMembers")}</p>
          )}
        </section>
      )}

      {!user ? (
        open && (
          <Link to="/login" state={{ from: location.pathname }} className="btn btn--primary">
            {t("teams.loginToJoin")}
          </Link>
        )
      ) : isOwner ? (
        <section className="panel">
          <h2>{t("teams.requestsTitle", { count: pending.length })}</h2>
          {pending.length === 0 ? (
            <p className="field-hint">{t("teams.noRequests")}</p>
          ) : (
            <ul className="request-list">
              {pending.map((r) => (
                <li key={r.id} className="request">
                  <p className="request__name">{r.student_name}</p>
                  {r.message && <p className="request__message">{r.message}</p>}
                  <div className="request__actions">
                    <button
                      type="button"
                      className="btn btn--primary"
                      disabled={busy || !open}
                      onClick={() => void decide(r, true)}
                    >
                      {t("teams.approve")}
                    </button>
                    <button
                      type="button"
                      className="btn btn--ghost"
                      disabled={busy}
                      onClick={() => void decide(r, false)}
                    >
                      {t("teams.reject")}
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {decided.length > 0 && (
            <ul className="plain-list">
              {decided.map((r) => (
                <li key={r.id}>
                  {r.student_name}:{" "}
                  <span className={`badge badge--${r.status === "approved" ? "registered" : "ended"}`}>
                    {t(`clubDetail.applicationStatus.${r.status}`, r.status)}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <div className="danger-zone">
            <button type="button" className="btn btn--danger" onClick={() => void remove()}>
              {t("teams.delete")}
            </button>
          </div>
        </section>
      ) : isMember ? null : myRequest === "pending" || myRequest === "rejected" ? (
        <p className={`badge ${myRequest === "pending" ? "badge--pending" : "badge--ended"}`}>
          {t(`teams.myRequest.${myRequest}`)}
        </p>
      ) : open && !sent ? (
        <section className="panel">
          <h2>{t("teams.joinTitle")}</h2>
          <form className="form" onSubmit={join}>
            <label className="field">
              <span>
                {t("teams.joinMessage")} <small>({t("common.optional")})</small>
              </span>
              <textarea
                rows={3}
                maxLength={1000}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
              />
            </label>
            <button type="submit" className="btn btn--primary" disabled={busy}>
              {t("teams.sendRequest")}
            </button>
          </form>
        </section>
      ) : null}

      {user?.role === "admin" && !isOwner && (
        <div className="danger-zone">
          <button type="button" className="btn btn--danger" onClick={() => void remove()}>
            {t("teams.adminDelete")}
          </button>
        </div>
      )}
    </article>
  );
}
