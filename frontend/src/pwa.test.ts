/// <reference types="node" />
import { readFileSync } from "node:fs";
import { vi } from "vitest";
import { registerServiceWorker } from "./pwa";

const fakeNav = (register = vi.fn().mockResolvedValue({ scope: "/" })) =>
  ({ serviceWorker: { register } }) as unknown as Navigator;

test("service worker yalnızca üretimde kaydedilir", async () => {
  const register = vi.fn().mockResolvedValue({ scope: "/" });
  expect(await registerServiceWorker(false, fakeNav(register))).toBeNull();
  expect(register).not.toHaveBeenCalled();
  await registerServiceWorker(true, fakeNav(register));
  expect(register).toHaveBeenCalledWith("/sw.js", { scope: "/" });
});

test("destek yoksa veya kayıt başarısızsa uygulama çalışmaya devam eder", async () => {
  expect(await registerServiceWorker(true, {} as Navigator)).toBeNull();
  const failing = vi.fn().mockRejectedValue(new Error("insecure"));
  expect(await registerServiceWorker(true, fakeNav(failing))).toBeNull();
});

test("manifest kurulabilir: 192 ve 512 ikon, maskable, standalone", () => {
  const m = JSON.parse(readFileSync("public/manifest.webmanifest", "utf8"));
  expect(m).toMatchObject({ start_url: "/", display: "standalone", theme_color: "#800020" });
  const sizes = m.icons.map((i: { sizes: string }) => i.sizes);
  expect(sizes).toEqual(expect.arrayContaining(["192x192", "512x512"]));
  expect(m.icons.some((i: { purpose: string }) => i.purpose === "maskable")).toBe(true);
});

test("service worker API ve medya isteklerini önbelleğe almaz", () => {
  const sw = readFileSync("public/sw.js", "utf8");
  expect(sw).toContain('url.pathname.startsWith("/api/")');
  expect(sw).toContain('url.pathname.startsWith("/media/")');
});
