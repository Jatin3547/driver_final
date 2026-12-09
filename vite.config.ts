import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import { readFileSync } from 'node:fs'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, import.meta.dirname, 'FLEETGUARD_')
  const { FLEETGUARD_VITE_HOST, FLEETGUARD_TLS_CERT, FLEETGUARD_TLS_KEY } = env
  if (Boolean(FLEETGUARD_TLS_CERT) !== Boolean(FLEETGUARD_TLS_KEY)) {
    throw new Error('Set both FLEETGUARD_TLS_CERT and FLEETGUARD_TLS_KEY for HTTPS.')
  }
  if (FLEETGUARD_VITE_HOST && !['localhost', '127.0.0.1', '::1'].includes(FLEETGUARD_VITE_HOST) && !FLEETGUARD_TLS_CERT) {
    throw new Error('Configure trusted HTTPS before binding FleetGuard to the local network.')
  }
  return {
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  server: {
    host: FLEETGUARD_VITE_HOST || '127.0.0.1',
    https: FLEETGUARD_TLS_CERT && FLEETGUARD_TLS_KEY
      ? { cert: readFileSync(FLEETGUARD_TLS_CERT), key: readFileSync(FLEETGUARD_TLS_KEY) }
      : undefined,
    port: 5173,
    strictPort: true,
    allowedHosts: ['localhost', '.ts.net', ...(env.FLEETGUARD_ALLOWED_HOSTS || '').split(',').map((host) => host.trim()).filter(Boolean)],
    fs: { deny: ['.env', '.env.*', '*.{crt,pem,key}', '**/.git/**', '**/backend/**', '**/certs.local/**'] },
    // Backend runtime output is intentionally outside the frontend module
    // graph. Ignoring it prevents SQLite WAL files, evidence recordings,
    // logs, Python caches, and Android build output from triggering Vite HMR
    // reloads while preserving normal source-code hot reload under src/.
    watch: {
      ignored: [
        '**/backend/**',
        '**/android-gps-tracker/**',
        '**/dist/**',
        '**/.gradle/**',
        '**/*.db', '**/*.db-*', '**/*.sqlite*',
        '**/*.mp4', '**/*.webm', '**/*.jpg', '**/*.jpeg',
        '**/*.log', '**/__pycache__/**', '**/*.pyc',
      ],
    },
    proxy: {
      '/api': {
        target: env.FLEETGUARD_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
        ws: true,
      },
    },
  },
  }
})
