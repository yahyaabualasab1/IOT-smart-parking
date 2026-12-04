import tailwind from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const proxy = { '/api': { target: env.VITE_DEV_PROXY_TARGET || 'http://127.0.0.1:8000', ws: true } }
  return {
    plugins: [react(), tailwind()],
    server: { host: '127.0.0.1', proxy },
    preview: { host: '127.0.0.1', proxy },
    test: { environment: 'jsdom', setupFiles: './src/test-setup.ts' },
  }
})
