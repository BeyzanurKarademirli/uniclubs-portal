import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import PageBackground, { shouldPlayVideo } from "./components/PageBackground";

const fakeWin = (wide: boolean, reduce = false, saveData = false) =>
  ({
    matchMedia: (q: string) => ({ matches: q.includes("min-width") ? wide : reduce }),
    navigator: { connection: { saveData } },
  }) as unknown as Window;

test("video yalnızca geniş ekranda, hareket azaltma ve veri tasarrufu kapalıyken oynar", () => {
  expect(shouldPlayVideo(fakeWin(true))).toBe(true);
  expect(shouldPlayVideo(fakeWin(false))).toBe(false);
  expect(shouldPlayVideo(fakeWin(true, true))).toBe(false);
  expect(shouldPlayVideo(fakeWin(true, false, true))).toBe(false);
  expect(shouldPlayVideo({ navigator: {} } as unknown as Window)).toBe(false);
});

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <PageBackground />
    </MemoryRouter>,
  ).container.querySelector(".page-bg")!;

test("giriş ve kayıt dışındaki sayfalarda havadan kampüs fotoğrafı", () => {
  for (const path of ["/", "/clubs", "/dashboard"]) {
    const bg = renderAt(path);
    expect(bg).toHaveAttribute("aria-hidden", "true");
    expect(bg.querySelector("img")).toHaveAttribute("src", "/backgrounds/kampus-hava.jpg");
    const portrait = bg.querySelector("source")!;
    expect(portrait).toHaveAttribute("srcset", "/backgrounds/kampus-hava-telefon.jpg");
    expect(portrait).toHaveAttribute("media", "(max-aspect-ratio: 4/5)");
    expect(bg.querySelector("video")).toBeNull();
  }
});

test("giriş ve kayıtta kapı videosu; oynatılamıyorsa (telefon, test ortamı) kapak fotoğrafı", () => {
  for (const path of ["/login", "/register"]) {
    const bg = renderAt(path);
    expect(bg).toHaveAttribute("aria-hidden", "true");
    expect(bg.querySelector("img")).toHaveAttribute("src", "/backgrounds/kampus.jpg");
  }
});
