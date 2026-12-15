import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 어드민 전용 Vite 설정 (팀 vite.config.ts 는 그대로 둔다).
//   npx vite --config vite.admin.config.ts          → http://localhost:5175/admin.html
//   npx vite build --config vite.admin.config.ts    → dist-admin/
const apiTarget = process.env.VITE_API_PROXY_TARGET ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5175,
    strictPort: true,
    proxy: {
      "/api": { target: apiTarget, changeOrigin: true },
    },
  },
  build: {
    outDir: "dist-admin",
    rollupOptions: { input: resolve(__dirname, "admin.html") },
  },
});
