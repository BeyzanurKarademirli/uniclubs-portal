/** Ortak biçimlendirme yardımcıları. Tarihler backend'den "YYYY-MM-DD", saatler "HH:MM:SS" gelir. */

/** "14:00:00" -> "14:00" */
export function shortTime(time: string): string {
  return time.slice(0, 5);
}

/** "2026-12-10" -> { day: "10", month: "Dec" } (etkinlik kartındaki tarih kutusu için) */
export function dateParts(date: string, locale = "en"): { day: string; month: string } {
  const d = new Date(`${date}T00:00:00`);
  return {
    day: String(d.getDate()),
    month: d.toLocaleString(locale, { month: "short" }),
  };
}

/** Yalnızca http/https bağlantılar güvenli kabul edilir (FR-07). */
export function safeUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}
