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

/**
 * Saat bilgisi olmayan gün ("2026-12-01", ör. puan yorumunun `rated_on` alanı, zaten Türkiye
 * günüdür). Saat dilimi dönüşümü yapılmaz; aksi halde UTC'nin gerisindeki tarayıcıda bir gün kayardı.
 */
export function formatDay(date: string, locale: string): string {
  return new Date(`${date}T00:00:00Z`).toLocaleDateString(locale, { timeZone: "UTC" });
}

/** Türkiye 2016'dan beri yaz saati uygulamıyor: sabit UTC+3. */
const ISTANBUL_OFFSET_MS = 3 * 60 * 60 * 1000;

/**
 * Tarih filtresi (date_from / date_to) için: Türkiye'deki bir günün başlangıcını veya sonunu,
 * backend'in beklediği saat dilimsiz UTC biçimine çevirir.
 * "2026-11-30" (başlangıç) -> "2026-11-29T21:00:00", (son) -> "2026-11-30T20:59:59"
 */
export function istanbulDayToUtc(date: string, edge: "start" | "end"): string {
  const [y, m, d] = date.split("-").map(Number);
  const startUtc = Date.UTC(y, m - 1, d) - ISTANBUL_OFFSET_MS;
  const ms = edge === "start" ? startUtc : startUtc + 24 * 60 * 60 * 1000 - 1000;
  return new Date(ms).toISOString().slice(0, 19);
}

/**
 * "Google Takvim'e ekle" bağlantısı (M18). Etkinlik tarihi/saati Türkiye yerel saatidir;
 * Google'a yerel saat + ctz=Europe/Istanbul gönderilir, böylece her saat diliminde doğru görünür.
 */
export function googleCalendarUrl(e: {
  title: string;
  event_date: string;
  event_time: string;
  duration_minutes: number;
  location?: string | null;
  description?: string | null;
  url?: string;
}): string {
  const [y, mo, d] = e.event_date.split("-").map(Number);
  const [h, mi] = e.event_time.split(":").map(Number);
  // Yalnızca takvim aritmetiği: UTC alanları "yerel saat" bileşenlerini taşır
  const start = new Date(Date.UTC(y, mo - 1, d, h, mi));
  const end = new Date(start.getTime() + e.duration_minutes * 60_000);
  const stamp = (t: Date) => t.toISOString().slice(0, 19).replace(/[-:]/g, "");
  const details = [e.description?.trim(), e.url].filter(Boolean).join("\n\n");
  const params = new URLSearchParams({
    action: "TEMPLATE",
    text: e.title,
    dates: `${stamp(start)}/${stamp(end)}`,
    ctz: APP_TIME_ZONE,
  });
  if (e.location) params.set("location", e.location);
  if (details) params.set("details", details);
  return `https://calendar.google.com/calendar/render?${params.toString()}`;
}
