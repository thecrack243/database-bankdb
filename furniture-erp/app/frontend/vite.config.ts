import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// In local development the frontend calls relative /api paths and Vite proxies
// them to the backend, so no CORS setup is needed. Set VITE_API_BASE_URL to
// call a backend directly (recommended for `vite preview` / production builds).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const proxyTarget = env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000';
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': { target: proxyTarget, changeOrigin: true },
        '/health': { target: proxyTarget, changeOrigin: true },
      },
    },
    preview: {
      port: 4173,
      proxy: {
        '/api': { target: proxyTarget, changeOrigin: true },
        '/health': { target: proxyTarget, changeOrigin: true },
      },
    },
  };
});
