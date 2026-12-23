/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development, `npm run dev` proxies /api to a server started with
// `video-gen app --headless --port 8765` (open /?token=… once on that port first).
export default defineConfig({
  plugins: [react()],
  // Floor kept on purpose (CLAUDE.md §1): the window must work in macOS 12's WebKit, Safari 15 at least.
  // Vite 8's default target (Baseline, Safari 16.4) would be too recent.
  build: { outDir: "dist", emptyOutDir: true, target: ["safari15", "chrome111", "firefox114"], cssTarget: ["safari15"] },
  server: { proxy: { "/api": "http://127.0.0.1:8765" }, fs: { allow: [".."] } }, // the icon lives in ../assets
  // the style sheets are read as text by compat.test.ts and contrast.test.ts: Vitest would otherwise stub it with "".
  test: { environment: "jsdom", globals: true, setupFiles: [], css: { include: [/\.css/] } },
});
