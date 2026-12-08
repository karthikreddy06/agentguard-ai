import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: './tests',
  workers: 1,
  timeout: 35_000,
  outputDir: '../.agentguard/phase5-browser-tests',
  use: {
    baseURL: process.env.AGENTGUARD_BROWSER_URL || 'http://127.0.0.1:5173',
    browserName: 'chromium',
    channel: 'chrome',
    screenshot: 'only-on-failure',
  },
})
