import { Buffer } from 'node:buffer'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { VitePWA } from 'vite-plugin-pwa'

// Installable app (Add to Home Screen / install from the browser). Only the app's own build files are cached, so the
// service worker never sees or stores API responses, which are session-specific and must always be fresh.
const pwa = VitePWA({
  // A new version installs in the background and takes over on the next full open, not mid-session. This keeps
  // open forms (and their autosave) from being swapped under the user.
  registerType: 'autoUpdate',
  injectRegister: 'auto',
  workbox: {
    skipWaiting: false,
    clientsClaim: false,
    globPatterns: ['**/*.{js,css,html,svg,png,woff2}'],
    navigateFallback: '/index.html',
    navigateFallbackDenylist: [/^\/api\//, /^\/blob-proxy/],
  },
  includeAssets: ['favicon.svg', 'apple-touch-icon.png'],
  manifest: {
    name: 'Customer Self Service Portal',
    short_name: 'Customer Self Service Portal',
    description: 'Your loans, drawdowns, refunds and account in one place',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    // The LAS blue band and the app canvas (styles/las tokens): the install splash and the browser's title bar match the app.
    background_color: '#f4f7fb',
    theme_color: '#1265c8',
    icons: [
      { src: 'pwa-192x192.png', sizes: '192x192', type: 'image/png' },
      { src: 'pwa-512x512.png', sizes: '512x512', type: 'image/png' },
      { src: 'pwa-maskable-512x512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
    ],
  },
})

// Dev-only: streams an Azure Blob file through the dev server so the browser can read it same-origin
// (no CORS) and show it inline instead of downloading it. Production needs the same on the backend.
const blobProxy = () => ({
  name: 'blob-proxy',
  configureServer(server) {
    server.middlewares.use('/blob-proxy', async (req, res) => {
      try {
        const target = new URL(new URL(req.url, 'http://localhost').searchParams.get('u'))
        if (target.protocol !== 'https:' || !target.hostname.endsWith('.blob.core.windows.net')) {
          res.statusCode = 400
          return res.end('Only Azure Blob URLs can be proxied.')
        }
        const upstream = await fetch(target)
        res.statusCode = upstream.status
        res.setHeader('Content-Type', 'application/pdf')
        res.setHeader('Content-Disposition', 'inline')
        res.end(Buffer.from(await upstream.arrayBuffer()))
      } catch {
        res.statusCode = 502
        res.end('Unable to fetch the document.')
      }
    })
  },
})

export default defineConfig({
  plugins: [react(), tailwindcss(), blobProxy(), pwa],
  // The page tests render the whole app through its routes; under a full parallel run the first test of a file can
  // pass 5 s (Vitest's default) on a busy machine, so they get more time.
  test: { testTimeout: 15000 },
})
