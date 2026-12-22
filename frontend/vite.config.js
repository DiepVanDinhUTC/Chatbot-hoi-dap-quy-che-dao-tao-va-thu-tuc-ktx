import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const backend = 'http://127.0.0.1:8000';
const apiProxy = {
  target: backend,
  changeOrigin: true,
  // Preserve cross-site rejection; translate only the dev server's own Origin.
  configure(proxy) {
    proxy.on('proxyReq', (proxyReq, request) => {
      if (request.headers.origin === `http://${request.headers.host}`) {
        proxyReq.setHeader('Origin', backend);
      }
    });
  },
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1', port: 5173, strictPort: true,
    proxy: { '/api': apiProxy },
  },
  preview: {
    host: '127.0.0.1', port: 4173, strictPort: true,
    proxy: { '/api': apiProxy },
  },
});
