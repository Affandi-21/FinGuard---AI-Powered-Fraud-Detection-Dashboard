import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// npm run dev: the page comes from Vite (port 5173) and /api/... is passed on to the FastAPI backend.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', rewrite: (path) => path.replace(/^\/api/, '') } } },
})
