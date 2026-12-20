import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// Dev: /api is proxied to the local API (scripts/local_api.py) or, with
// VITE_API_PROXY set (e.g. `--mode aws` + .env.aws.local), to the deployed
// API Gateway / CloudFront URL. Prod: same origin via CloudFront.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: { "/api": { target: env.VITE_API_PROXY || "http://127.0.0.1:8787", changeOrigin: true } },
    },
    build: { sourcemap: false, target: "es2022" },
  };
});
