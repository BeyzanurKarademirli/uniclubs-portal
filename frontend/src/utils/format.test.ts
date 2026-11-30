import { formatDate, formatDateTime, parseUtc } from "./format";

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
