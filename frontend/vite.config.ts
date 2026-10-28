import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Screens and assets still served by FastAPI while the move to React happens in stages.
const SERVER = 'http://127.0.0.1:8000'
const SERVER_PATHS = ['/api', '/static', '/login', '/logout', '/datasets', '/policies', '/runs', '/graph']

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  // FastAPI serves the built app (frontend/dist) at /app/, next to the server pages.
  base: '/app/',
  server: {
    // In development the browser talks only to Vite (localhost:5173), which forwards these paths
    // to FastAPI. One origin for the browser, so the session cookie works and no CORS is needed.
    proxy: Object.fromEntries(SERVER_PATHS.map((p) => [p, SERVER])),
  },
})
