import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The browser only ever talks to Spring Boot (/api); in development Vite
// forwards those calls so there is no cross-origin setup to maintain.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8080" },
  },
});
