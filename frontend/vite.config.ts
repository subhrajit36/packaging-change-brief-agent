import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In dev, Vite serves the UI on :5173 and proxies /api to FastAPI on :8000.
// In prod, FastAPI serves the built files itself (same origin, no proxy).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  server: {
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/debug": { target: "http://127.0.0.1:8000", changeOrigin: true },
    },
  },
});
