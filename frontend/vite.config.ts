import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";

// Backend for the dev proxy; override with SILVIX_API (e.g. an isolated QA instance).
const API = process.env.SILVIX_API ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    port: 5173,
    proxy: {
      // Proxy API calls to the FastAPI backend during development. Uploaded files are
      // NOT public: they are fetched through authenticated /api endpoints.
      "/api": {
        target: API,
        changeOrigin: true,
      },
    },
  },
});
