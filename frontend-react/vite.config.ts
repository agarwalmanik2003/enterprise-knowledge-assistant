import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'BACKEND_')
  const target = env.BACKEND_ORIGIN || 'http://127.0.0.1:8000'
  const proxy = { target, changeOrigin: true }

  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: { '/api/v1/': proxy, '^/health$': proxy },
    },
  }
})
