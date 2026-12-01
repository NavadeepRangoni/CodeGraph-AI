import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    // Fail loudly if the port is taken instead of silently picking another.
    strictPort: true,
    proxy: {
      // The browser calls /api/... on the Vite server, which forwards the
      // request to FastAPI. The browser sees one origin, so no CORS is needed.
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
