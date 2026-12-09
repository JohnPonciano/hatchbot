import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'DOT_')
  const proxy = { '/api': { target: env.DOT_API_URL ?? 'http://127.0.0.1:8000', ws: true } }
  return { server: { proxy }, preview: { proxy } }
})
