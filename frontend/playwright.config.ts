import { defineConfig } from '@playwright/test'

const preview = process.env.E2E_BASE_URL
const baseURL = preview || 'http://127.0.0.1:4292'

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.ts',
  use: { baseURL, channel: 'chrome' },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1440, height: 900 } } },
    {
      name: 'mobile',
      use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
    },
  ],
  // Use the same standalone build and static assets as the production container.
  webServer: preview
    ? undefined
    : {
        command: [
          'cp -R public .next/standalone/',
          'cp -R .next/static .next/standalone/.next/',
          'node .next/standalone/server.js',
        ].join(' && '),
        env: { HOSTNAME: '127.0.0.1', PORT: '4292', APP_ORIGIN: baseURL },
        url: baseURL,
      },
})
