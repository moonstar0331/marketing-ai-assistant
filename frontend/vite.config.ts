import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'APP_');
  return {
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': { target: env.APP_DEV_API ?? 'http://127.0.0.1:8765', changeOrigin: false },
      },
    },
  };
});
