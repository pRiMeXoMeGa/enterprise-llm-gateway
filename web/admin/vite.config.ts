import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": "/src" } },
  server: {
    // During development the Control API runs on its own port; in Compose the website server passes /api on.
    proxy: { "/api": "http://127.0.0.1:8001" },
  },
  // No file is put inline as a data: address: the page security policy (nginx.conf) allows only files
  // from the product itself, so an inlined font would be blocked.
  build: { sourcemap: false, assetsInlineLimit: 0 },
  test: { include: ["src/**/*.test.{ts,tsx}"], environment: "node" },
});
