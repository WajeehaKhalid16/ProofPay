import { fileURLToPath } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// The single .env file lives at the repository root. Only variables prefixed
// with VITE_ are ever read here or exposed to browser code, so backend secrets
// (for example PayPal credentials) can never reach the frontend bundle.
const envDir = fileURLToPath(new URL('..', import.meta.url))

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, envDir, 'VITE_')
  const backendUrl = env.VITE_DEV_BACKEND_URL || 'http://127.0.0.1:8000'

  return {
    envDir,
    envPrefix: 'VITE_',
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      // In development the browser calls /api on the Vite origin and Vite
      // forwards it to FastAPI, so no backend URL is baked into the bundle.
      proxy: {
        '/api': { target: backendUrl, changeOrigin: true },
      },
    },
  }
})
