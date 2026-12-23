import process from 'node:process'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

function parseHostname(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return null
  try {
    return new URL(rawUrl.trim()).hostname || null
  } catch {
    return null
  }
}

function resolveAllowedHosts(env) {
  const hosts = new Set([
    'localhost',
    '127.0.0.1',
    '.ts.net',
    '.trycloudflare.com',
  ])

  const frontendHost = parseHostname(env.VITE_FRONTEND_BASE_URL)
  if (frontendHost) {
    hosts.add(frontendHost)
  }

  const extraHosts = (env.VITE_ALLOWED_HOSTS || '')
    .split(',')
    .map((host) => host.trim())
    .filter(Boolean)
  for (const host of extraHosts) {
    hosts.add(host)
  }

  return Array.from(hosts)
}

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')

  return {
    plugins: [
      react({
        jsxRuntime: 'automatic',
      }),
      tailwindcss(),
    ],
    esbuild: {
      jsx: 'automatic',
    },
    server: {
      host: true,
      port: 5173,
      allowedHosts: resolveAllowedHosts(env),
    },
    test: {
      environment: 'jsdom',
      setupFiles: ['./src/test/setup.js'],
      globals: true,
      env: {
        VITE_API_BASE_URL: 'http://test-api.example.com',
        VITE_LIVEKIT_URL: 'wss://test.livekit.cloud',
        VITE_CLERK_PUBLISHABLE_KEY: 'pk_test_example',
      },
    },
  }
})
