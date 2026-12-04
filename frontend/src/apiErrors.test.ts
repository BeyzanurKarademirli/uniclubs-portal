import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import en from "./i18n/en.json";

/** Backend'in döndürebildiği her hata kodunun ön yüzde çevirisi olmalı (kullanıcı ham kod görmesin). */
function pyFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) return name === "__pycache__" ? [] : pyFiles(p);
    return p.endsWith(".py") ? [p] : [];
  });
}

function backendCodes(): Set<string> {
  const codes = new Set<string>();
  const appErr = /AppError\(\s*\d+,\s*"([a-z_]+)"/g;
  const conflict = /conflict\(\s*(?:f?"[^"]*"|\n[^\n]*?),\s*"([a-z_]+)"\s*\)/g;
  const body = /_body\(\s*"([a-z_]+)"/g;
  const response = /ErrorResponse\(\s*code="([a-z_]+)"/g;
  for (const f of pyFiles(resolve(__dirname, "../../backend/app"))) {
    const src = readFileSync(f, "utf8");
    for (const re of [appErr, conflict, body, response])
      for (const m of src.matchAll(re)) codes.add(m[1]);
  }
  return codes;
}

// Kod olarak değil istemci tarafında ele alınanlar: internal_error genel mesajdır.
test("backend hata kodlarının tümü apiErrors altında çevrilmiş", () => {
  const codes = backendCodes();
  expect(codes.size).toBeGreaterThan(40); // tarama gerçekten çalıştı
  const have = new Set(Object.keys(en.apiErrors));
  const missing = [...codes].filter((c) => !have.has(c)).sort();
  expect(missing).toEqual([]);
});
