import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { api, unwrap, type Schemas } from "../../api/client";
import EmptyState from "../../components/EmptyState";
import { useApiError } from "../../hooks/useApiError";
import ClubAdminShell, { type Club } from "./ClubAdminShell";
import "./ClubAnalytics.css";

type Analytics = Schemas["ClubAnalytics"];
type Month = Schemas["MonthlyTrend"];

const isDate = (v: string | null) => (v && /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : "");
const EXPORT_KINDS = ["members", "registrations", "attendance"] as const;
const EXPORT_FORMATS = ["xlsx", "csv"] as const;

/** Etkinlik olmayan ayları sıfırla doldurur; böylece eksen boşluk atlamaz. */
export function fillMonths(trend: Month[]): Month[] {
  if (trend.length === 0) return [];
  const byMonth = new Map(trend.map((m) => [m.month, m]));
  const [y0, m0] = trend[0].month.split("-").map(Number);
  const [y1, m1] = trend[trend.length - 1].month.split("-").map(Number);
  const out: Month[] = [];
  for (let y = y0, m = m0; y < y1 || (y === y1 && m <= m1); m === 12 ? ((m = 1), y++) : m++) {
    const key = `${y}-${String(m).padStart(2, "0")}`;
    out.push(
      byMonth.get(key) ?? {
        month: key,
        event_count: 0,
        registered_count: 0,
        attended_count: 0,
        completed_registered_count: 0,
        no_show_count: 0,
        no_show_rate: null,
      },
    );
  }
  return out;
}

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);

/** Kulüp analitiği (M21) ve dışa aktarma (M23). Tarih aralığı Türkiye günü, adres çubuğunda. */
export default function ClubAnalyticsPage() {
  const { t } = useTranslation();
  return (
    <ClubAdminShell title={t("pages.clubAdminAnalytics")}>{(club) => <AnalyticsView club={club} />}</ClubAdminShell>
  );
}

function AnalyticsView({ club }: { club: Club }) {
  const { t, i18n } = useTranslation();
  const errorText = useApiError();
  const [params, setParams] = useSearchParams();
  const from = isDate(params.get("from"));
  const to = isDate(params.get("to"));
  const [data, setData] = useState<Analytics | null>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let active = true;
    setError(null);
    api
      .GET("/api/v1/clubs/{club_id}/analytics", {
        params: { path: { club_id: club.id }, query: { date_from: from || undefined, date_to: to || undefined } },
      })
      .then((r) => active && setData(unwrap(r)))
      .catch((e) => active && setError(e));
    return () => {
      active = false;
    };
  }, [club.id, from, to]);

  const setRange = (k: "from" | "to", v: string) =>
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev);
        if (v) p.set(k, v);
        else p.delete(k);
        return p;
      },
      { replace: true },
    );

  const range = new URLSearchParams();
  if (from) range.set("date_from", from);
  if (to) range.set("date_to", to);
  const qs = range.toString() ? `?${range}` : "";
  const monthName = (key: string) => {
    const [y, m] = key.split("-").map(Number);
    return new Date(Date.UTC(y, m - 1, 1)).toLocaleString(i18n.language, { month: "short", year: "2-digit", timeZone: "UTC" });
  };

  return (
    <>
      <form className="filter-bar analytics-range" onSubmit={(e) => e.preventDefault()}>
        <label className="field">
          <span>{t("systemAdmin.audit.from")}</span>
          <input type="date" value={from} max={to || undefined} onChange={(e) => setRange("from", e.target.value)} />
        </label>
        <label className="field">
          <span>{t("systemAdmin.audit.to")}</span>
          <input type="date" value={to} min={from || undefined} onChange={(e) => setRange("to", e.target.value)} />
        </label>
        {(from || to) && (
          <button type="button" className="btn btn--ghost" onClick={() => setParams({}, { replace: true })}>
            {t("analytics.allTime")}
          </button>
        )}
      </form>

      {error ? (
        <p className="alert alert--error" role="alert">
          {errorText(error)}
        </p>
      ) : !data ? (
        <p role="status">{t("common.loading")}</p>
      ) : (
        <>
          <section aria-label={t("analytics.summary")}>
            <div className="kpi-grid--club analytics-kpis">
              {[
                [data.event_count, t("analytics.kpi.events")],
                [data.registered_count, t("analytics.kpi.registered")],
                [data.attended_count, t("analytics.kpi.attended")],
                [pct(data.no_show_rate), t("analytics.kpi.noShowRate")],
                [data.average_rating == null ? "—" : data.average_rating.toFixed(1), t("analytics.kpi.avgRating", { count: data.rating_count })],
              ].map(([v, label]) => (
                <div key={String(label)} className="kpi">
                  <span className="kpi__value">{v}</span>
                  <span className="kpi__label">{label}</span>
                </div>
              ))}
            </div>
          </section>

          {data.event_count === 0 ? (
            <EmptyState title={t("analytics.empty")} />
          ) : (
            <>
              <TrendChart months={fillMonths(data.monthly_trend)} monthName={monthName} />
              <RatingChart data={data} />
            </>
          )}

          <section className="panel">
            <h2>{t("analytics.waitlist.title")}</h2>
            <dl className="facts">
              <div>
                <dt>{t("analytics.waitlist.waiting")}</dt>
                <dd>{data.waitlist.waiting_count}</dd>
              </div>
              <div>
                <dt>{t("analytics.waitlist.promoted")}</dt>
                <dd>{data.waitlist.promoted_count}</dd>
              </div>
              <div>
                <dt>{t("analytics.waitlist.left")}</dt>
                <dd>{data.waitlist.left_count}</dd>
              </div>
              <div>
                <dt>{t("analytics.waitlist.promotionRate")}</dt>
                <dd>{pct(data.waitlist.promotion_rate)}</dd>
              </div>
            </dl>
          </section>
        </>
      )}

      <section className="panel">
        <h2>{t("analytics.export.title")}</h2>
        <p className="field-hint">{t("analytics.export.hint")}</p>
        <ul className="export-list">
          {EXPORT_KINDS.map((kind) => (
            <li key={kind} className="admin-item admin-item--compact">
              <span className="admin-item__title">{t(`analytics.export.${kind}`)}</span>
              <span className="admin-item__actions">
                {EXPORT_FORMATS.map((f) => (
                  <a
                    key={f}
                    className="btn btn--ghost"
                    href={`/api/v1/clubs/${club.id}/export/${kind}.${f}${qs}`}
                    download={`club-${club.id}-${kind}.${f}`}
                    aria-label={t("analytics.export.downloadLabel", { what: t(`analytics.export.${kind}`), format: f === "xlsx" ? "Excel" : "CSV" })}
                  >
                    {f === "xlsx" ? "Excel" : "CSV"}
                  </a>
                ))}
              </span>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

/** Aylık kayıt ve katılım: gruplanmış sütunlar, tek eksen, gösterge + üzerine gelince değer, tablo görünümü. */
function TrendChart({ months, monthName }: { months: Month[]; monthName: (k: string) => string }) {
  const { t } = useTranslation();
  const max = Math.max(1, ...months.map((m) => Math.max(m.registered_count, m.attended_count)));
  const ticks = [max, Math.round(max / 2), 0];
  return (
    <section className="panel">
      <h2>{t("analytics.trend.title")}</h2>
      <ul className="chart-legend" aria-hidden="true">
        <li>
          <span className="chart-swatch chart-swatch--reg" />
          {t("analytics.trend.registered")}
        </li>
        <li>
          <span className="chart-swatch chart-swatch--att" />
          {t("analytics.trend.attended")}
        </li>
      </ul>
      <div className="bar-chart" role="img" aria-label={t("analytics.trend.aria")}>
        <div className="bar-chart__axis" aria-hidden="true">
          {ticks.map((v, i) => (
            <span key={i}>{v}</span>
          ))}
        </div>
        <div className="bar-chart__plot">
          {months.map((m) => (
            <div key={m.month} className="bar-chart__group" tabIndex={0}>
              <div className="bar-chart__bars">
                <span className="bar bar--reg" style={{ height: `${(m.registered_count / max) * 100}%` }} />
                <span className="bar bar--att" style={{ height: `${(m.attended_count / max) * 100}%` }} />
              </div>
              <span className="bar-chart__label">{monthName(m.month)}</span>
              <span className="chart-tip" role="tooltip">
                <strong>{monthName(m.month)}</strong>
                <span>
                  <i className="chart-swatch chart-swatch--reg" /> {t("analytics.trend.registered")}: {m.registered_count}
                </span>
                <span>
                  <i className="chart-swatch chart-swatch--att" /> {t("analytics.trend.attended")}: {m.attended_count}
                </span>
                <span>{t("analytics.trend.events", { count: m.event_count })}</span>
              </span>
            </div>
          ))}
        </div>
      </div>
      <details className="chart-table">
        <summary>{t("analytics.showTable")}</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">{t("analytics.trend.month")}</th>
              <th scope="col">{t("analytics.kpi.events")}</th>
              <th scope="col">{t("analytics.trend.registered")}</th>
              <th scope="col">{t("analytics.trend.attended")}</th>
              <th scope="col">{t("analytics.kpi.noShowRate")}</th>
            </tr>
          </thead>
          <tbody>
            {months.map((m) => (
              <tr key={m.month}>
                <th scope="row">{monthName(m.month)}</th>
                <td>{m.event_count}</td>
                <td>{m.registered_count}</td>
                <td>{m.attended_count}</td>
                <td>{pct(m.no_show_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}

/** Puan dağılımı: tek seri yatay çubuklar, 5'ten 1'e, sayı çubuğun sonunda. */
function RatingChart({ data }: { data: Analytics }) {
  const { t } = useTranslation();
  const buckets = [...data.rating_distribution].sort((a, b) => b.score - a.score);
  const max = Math.max(1, ...buckets.map((b) => b.count));
  return (
    <section className="panel">
      <h2>{t("analytics.ratings.title")}</h2>
      {data.rating_count === 0 ? (
        <p className="field-hint">{t("analytics.ratings.none")}</p>
      ) : (
        <ul className="rating-bars" aria-label={t("analytics.ratings.title")}>
          {buckets.map((b) => (
            <li key={b.score}>
              <span className="rating-bars__score">{t("analytics.ratings.stars", { count: b.score })}</span>
              <span className="rating-bars__track">
                <span className="rating-bars__fill" style={{ width: `${(b.count / max) * 100}%` }} />
              </span>
              <span className="rating-bars__count">{b.count}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
