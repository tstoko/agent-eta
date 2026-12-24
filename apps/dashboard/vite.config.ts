import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  base: "/dashboard/",
  plugins: [react()],
  build: {
    target: "es2023",
    // The server's policy allows no inline content, and a preload helper would be inline code.
    modulePreload: false,
    assetsInlineLimit: 0,
  },
  // `npm run dev` with a running `make serve`. Same origin for the browser, as in production.
  server: { proxy: { "/v1": "http://127.0.0.1:8000" } },
});
