import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import PageBackground, { shouldPlayVideo, videoOrientation } from "./components/PageBackground";

const fakeWin = (reduce = false, saveData = false, portrait = false) =>
  ({
    matchMedia: (q: string) => ({ matches: q.includes("aspect-ratio") ? portrait : reduce }),
    navigator: { connection: { saveData } },
  }) as unknown as Window;

test("video telefonda da oynar; hareket azaltma veya veri tasarrufu açıksa oynamaz", () => {
  expect(shouldPlayVideo(fakeWin())).toBe(true);
  expect(shouldPlayVideo(fakeWin(true))).toBe(false);
  expect(shouldPlayVideo(fakeWin(false, true))).toBe(false);
  expect(shouldPlayVideo({ navigator: {} } as unknown as Window)).toBe(false);
});

test("dikey ekranda telefon videosu, yatay ekranda masaüstü videosu seçilir", () => {
  expect(videoOrientation(fakeWin(false, false, true))).toBe("portrait");
  expect(videoOrientation(fakeWin(false, false, false))).toBe("landscape");
  expect(videoOrientation({} as Window)).toBe("landscape");
});

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <PageBackground />
    </MemoryRouter>,
  ).container.querySelector(".page-bg")!;

test("giriş ve kayıt dışındaki sayfalarda gün batımı kampüs fotoğrafı", () => {
  for (const path of ["/", "/clubs", "/dashboard"]) {
    const bg = renderAt(path);
    expect(bg).toHaveAttribute("aria-hidden", "true");
    expect(bg).toHaveClass("page-bg--photo");
    expect(bg.querySelector("img")).toHaveAttribute("src", "/backgrounds/kampus-gunbatimi.jpg");
    const portrait = bg.querySelector("source")!;
    expect(portrait).toHaveAttribute("srcset", "/backgrounds/kampus-gunbatimi-telefon.jpg");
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
