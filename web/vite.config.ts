import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: `npm run dev` serves the UI on 5175 and proxies /api to a runtime on 8070.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5175,
    strictPort: true,
    fs: { allow: [".", "../docs/guide"] },
    proxy: { "/api": { target: "http://127.0.0.1:8070", changeOrigin: true } },
  },
});
