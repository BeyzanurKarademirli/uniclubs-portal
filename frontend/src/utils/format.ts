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

/** Etkinlikler ve gösterim Türkiye saatine göredir (doküman Bölüm 3: Europe/Istanbul). */
export const APP_TIME_ZONE = "Europe/Istanbul";

/**
 * Backend kayıt zaman damgalarını (created_at, rated_at ...) UTC olarak ve saat dilimi
 * bilgisi OLMADAN gönderir (backend/app/core/clock.py). Bunları UTC kabul edip
 * Türkiye saatiyle gösteririz; aksi halde tarayıcı yerel saat sanar ve 3 saat kayar.
 */
export function parseUtc(timestamp: string): Date {
  const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(timestamp);
  return new Date(hasZone ? timestamp : `${timestamp}Z`);
}

export function formatDateTime(timestamp: string, locale: string): string {
  return parseUtc(timestamp).toLocaleString(locale, {
    dateStyle: "medium",
    timeStyle: "short",
    timeZone: APP_TIME_ZONE,
  });
}

export function formatDate(timestamp: string, locale: string): string {
  return parseUtc(timestamp).toLocaleDateString(locale, { timeZone: APP_TIME_ZONE });
}
