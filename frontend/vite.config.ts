import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const project = fileURLToPath(new URL('../', import.meta.url));
  const env = loadEnv(mode, project, 'APP_');
  return {
    envDir: project,
    build: { outDir: env.APP_STATIC_DIR ? resolve(project, env.APP_STATIC_DIR) : 'dist' },
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': { target: env.APP_DEV_API ?? `http://127.0.0.1:${env.APP_LOCAL_PORT ?? '8766'}`, changeOrigin: false },
      },
    },
  };
});
