/// <reference types="node" />
import { readFileSync } from "node:fs";

// Vitest CSS içe aktarımlarını boş döndürdüğü için dosya diskten okunur (çalışma dizini: frontend/).
const css = readFileSync("src/styles/theme.css", "utf8").replace(
  /\/\*[\s\S]*?\*\//g,
  "",
);

// Bozuk CSS sessizce sonraki tüm kuralları geçersiz kılar; diğer testler bunu yakalamaz.
test("theme.css: süslü parantezler dengeli ve kurallar iç içe değil (@media hariç)", () => {
  expect(css.length).toBeGreaterThan(1000);
  const stack: string[] = [];
  css.split("\n").forEach((line, i) => {
    for (const ch of line) {
      if (ch === "{") {
        const parent = stack[stack.length - 1];
        if (parent && !parent.startsWith("@")) {
          throw new Error(`Line ${i + 1}: new rule opened before previous closed: "${line.trim()}"`);
        }
        stack.push(line.trim());
      } else if (ch === "}") {
        if (!stack.pop()) throw new Error(`Line ${i + 1}: extra "}"`);
      }
    }
  });
  expect(stack).toEqual([]);
});
