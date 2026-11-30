import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Geliştirmede ve `vite preview`'da (PWA denemesi) /api ve /media istekleri FastAPI'ye gider
const proxy = {
  "/api": "http://localhost:8000",
  "/media": "http://localhost:8000",
};

export default defineConfig({
  plugins: [react()],
  server: { proxy },
  preview: { proxy },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/setupTests.ts",
  },
});
