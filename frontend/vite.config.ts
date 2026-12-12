/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser talks only to our own origin; the dev server proxies to the API.
// Provider credentials never reach the frontend.
const api = process.env.TV_API_ORIGIN ?? "http://localhost:8000";
const proxy = {
  "/api": { target: api, changeOrigin: false },
  "/ws": { target: api.replace(/^http/, "ws"), ws: true },
};

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy },
  preview: { port: 4173, proxy },
  build: { sourcemap: false, target: "es2022" },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
