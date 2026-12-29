import { defineConfig } from "vite";
import react from "@tailwindcss/vite";
import reactPlugin from "@vitejs/plugin-react";
import { execSync } from "node:child_process";
import path from "node:path";

const apiTarget = process.env.VITE_API_TARGET || "http://127.0.0.1:8000";

function resolveBuildCommit(): string {
  const fromEnv = process.env.VITE_BUILD_SHA || process.env.CF_PAGES_COMMIT_SHA || process.env.GITHUB_SHA;
  if (fromEnv && fromEnv.trim()) return fromEnv.trim().slice(0, 8);
  try {
    return execSync("git rev-parse --short=8 HEAD", { stdio: ["ignore", "pipe", "ignore"] })
      .toString("utf-8")
      .trim();
  } catch {
    return "dev";
  }
}

const buildCommit = resolveBuildCommit();
const buildTime = new Date().toISOString();
const buildVersion = `${buildCommit}-${buildTime.slice(0, 16).replace(/[-:T]/g, "")}`;

export default defineConfig(({ command }) => ({
  define: {
    __APP_BUILD_INFO__: JSON.stringify({
      version: buildVersion,
      commit: buildCommit,
      builtAt: buildTime,
    }),
  },
  plugins: [
    reactPlugin(),
    react(),
    ...(command === "build"
      ? [
          {
            name: "strip-dev-previews",
            enforce: "pre" as const,
            resolveId(id: string) {
              if (id === "@/pages/Previews/DesignPreviews" || id.endsWith("/pages/Previews/DesignPreviews")) {
                return "\0virtual:empty-previews";
              }
              return null;
            },
            load(id: string) {
              if (id === "\0virtual:empty-previews") {
                return "export default function DesignPreviews() { return null; }";
              }
              return null;
            },
          },
          {
            name: "emit-version-manifest",
            generateBundle() {
              this.emitFile({
                type: "asset",
                fileName: "version.json",
                source: JSON.stringify(
                  {
                    version: buildVersion,
                    commit: buildCommit,
                    builtAt: buildTime,
                  },
                  null,
                  2
                ),
              });
            },
          },
        ]
      : []),
  ],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (
            id.includes("/react-dom/") ||
            id.includes("/react/") ||
            id.includes("/scheduler/") ||
            id.includes("/react-router")
          ) {
            return "react-vendor";
          }
          if (id.includes("/@tanstack/")) return "query-vendor";
          if (
            id.includes("/motion/") ||
            id.includes("/motion-dom/") ||
            id.includes("/motion-utils/") ||
            id.includes("/framer-motion/") ||
            id.includes("/gsap/") ||
            id.includes("/@gsap/") ||
            id.includes("/ogl/")
          ) {
            return "motion-vendor";
          }
          if (id.includes("/lightweight-charts/") || id.includes("/fancy-canvas/")) {
            return "charts-vendor";
          }
          if (
            id.includes("/@xyflow/") ||
            id.includes("/dagre/") ||
            id.includes("/graphlib/") ||
            id.includes("/d3-")
          ) {
            return "flow-vendor";
          }
          if (id.includes("/lucide-react/") || id.includes("/@hugeicons/")) {
            return "icons-vendor";
          }
          if (id.includes("/cmdk/") || id.includes("/@radix-ui/")) {
            return "ui-vendor";
          }
          return undefined;
        },
      },
    },
  },
  server: {
    host: true,
    port: 5173,
    watch: {
      ignored: ["**/src-tauri/**"],
    },
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/auth": {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
  preview: {
    port: 4173,
    proxy: {
      "/api": {
        target: apiTarget,
        changeOrigin: true,
      },
      "/auth": {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
}));
