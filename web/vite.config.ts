import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, send API calls through Envoy so routing matches production.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: "http://localhost:8080", ws: true },
    },
  },
});
