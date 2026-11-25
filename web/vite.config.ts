import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on :5173. /api/* is proxied to the FastAPI backend on :8000 (prefix stripped),
// so the browser only ever talks to one origin.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    // the Help page imports ../docs/USER_GUIDE.md (?raw), which lives outside web/
    fs: { allow: [".", "../docs"] },
    proxy: {
      "/api": {
        target: "http://localhost:8000",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  build: {
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        // charts (recharts + d3) in their own chunk; the Help page is lazy-loaded (App.tsx)
        manualChunks: (id) => (/node_modules[\\/](recharts|d3-|victory-vendor)/.test(id) ? "charts" : undefined),
      },
    },
  },
});
