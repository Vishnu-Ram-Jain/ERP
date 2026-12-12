import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath, URL } from "node:url";

// Backend for the dev proxy; override with SILVIX_API (e.g. an isolated QA instance).
const API = process.env.SILVIX_API ?? "http://localhost:8000";

// The only directory the dev server may read source files from. backend/ (with .env,
// silvix.db and private uploads) sits outside it.
const FRONTEND_ROOT = fileURLToPath(new URL(".", import.meta.url));

/*
 * Dev-server security. Layered, so no single setting is the only boundary:
 *  - listen on the IPv4 loopback only (not the LAN; never use --host),
 *  - no CORS: other websites open in the browser can't read dev-server responses
 *    (the app itself is same-origin and reaches the API through the proxy),
 *  - Host-header check stays at Vite's default (localhost / IPs only: blocks DNS rebinding),
 *  - files served only from FRONTEND_ROOT (fs.allow), with secrets denied inside it.
 */
const DEV_HOST = "127.0.0.1";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    host: DEV_HOST,
    strictPort: true,
    cors: false,
    fs: {
      strict: true,
      allow: [FRONTEND_ROOT],
      // Vite's defaults (replaced when set) plus databases and private keys.
      deny: [".env", ".env.*", "*.{crt,pem,key}", "**/.git/**", "*.db", "*.sqlite", "*.sqlite3"],
    },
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
  // `vite preview` (serving a production build locally) gets the same exposure rules.
  preview: {
    host: DEV_HOST,
    strictPort: true,
    cors: false,
  },
});
