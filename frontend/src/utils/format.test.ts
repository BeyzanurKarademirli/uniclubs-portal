import {
  formatDate,
  formatDateTime,
  formatDay,
  googleCalendarUrl,
  istanbulDayToUtc,
  parseUtc,
} from "./format";

test("backend'in saat dilimsiz UTC zaman damgası UTC olarak okunur", () => {
  expect(parseUtc("2026-11-30T05:48:34").toISOString()).toBe("2026-11-30T05:48:34.000Z");
  expect(parseUtc("2026-11-30T05:48:34Z").toISOString()).toBe("2026-11-30T05:48:34.000Z");
  expect(parseUtc("2026-11-30T08:48:34+03:00").toISOString()).toBe("2026-11-30T05:48:34.000Z");
});

test("gösterim Türkiye saatiyle yapılır (UTC+3)", () => {
  expect(formatDateTime("2026-11-30T05:48:34", "en")).toBe("Nov 30, 2026, 8:48 AM");
  // UTC 22:30 Türkiye'de ertesi gün 01:30'dur
  expect(formatDate("2026-11-29T22:30:00", "en")).toBe("11/30/2026");
});

test("saatsiz gün (rated_on) kaydırılmadan gösterilir (D-022)", () => {
  expect(formatDay("2026-12-01", "en")).toBe("12/1/2026");
  expect(formatDay("2026-01-01", "tr")).toBe("01.01.2026");
});

test("Türkiye günü filtresi UTC'ye çevrilir", () => {
  expect(istanbulDayToUtc("2026-11-30", "start")).toBe("2026-11-29T21:00:00");
  expect(istanbulDayToUtc("2026-11-30", "end")).toBe("2026-11-30T20:59:59");
  expect(istanbulDayToUtc("2027-01-01", "start")).toBe("2026-12-31T21:00:00");
});

test("Google Takvim bağlantısı: Türkiye yerel saati, süre ve gece yarısını aşan etkinlik", () => {
  const url = new URL(
    googleCalendarUrl({
      title: "Bahar Konseri", event_date: "2026-12-31", event_time: "23:30:00",
      duration_minutes: 90, location: "Amfi", description: "Canlı müzik", url: "https://x.edu/events/3",
    }),
  );
  expect(url.origin + url.pathname).toBe("https://calendar.google.com/calendar/render");
  expect(url.searchParams.get("action")).toBe("TEMPLATE");
  expect(url.searchParams.get("text")).toBe("Bahar Konseri");
  expect(url.searchParams.get("dates")).toBe("20261231T233000/20270101T010000");
  expect(url.searchParams.get("ctz")).toBe("Europe/Istanbul");
  expect(url.searchParams.get("location")).toBe("Amfi");
  expect(url.searchParams.get("details")).toBe("Canlı müzik\n\nhttps://x.edu/events/3");
});
