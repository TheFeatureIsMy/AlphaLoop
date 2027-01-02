import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  // A cold Vite dev server spends ~10s transforming the lazy /trade workbench graph,
  // which alone can exhaust a 45s budget in the test that visits three workbenches.
  timeout: 90_000,
  reporter: [["line"]],
  use: {
    baseURL: "http://127.0.0.1:5173",
    channel: "chrome",
    headless: true,
    viewport: { width: 1440, height: 1000 },
  },
});
