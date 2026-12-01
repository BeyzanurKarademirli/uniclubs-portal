import { render } from "@testing-library/react";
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

test("arka plan ekran okuyucudan gizli; video yoksa kapak fotoğrafı gösterilir", () => {
  const { container } = render(<PageBackground />);
  const bg = container.querySelector(".page-bg")!;
  expect(bg).toHaveAttribute("aria-hidden", "true");
  expect(bg.querySelector("img")).toHaveAttribute("src", "/backgrounds/kampus.jpg");
});
