import { defineConfig, devices } from '@playwright/test';

/**
 * Dedicated Stage 0 benchmark runner config.
 * It is separate from `playwright.config.ts`, so normal e2e/CI runs do not
 * execute the long OCR corpus run.
 */
export default defineConfig({
  testDir: './e2e/bench',
  testMatch: '**/*.spec.ts',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: !!process.env.CI,
  timeout: 60 * 60 * 1000,
  reporter: [['list']],
  use: {
    baseURL: 'https://localhost:5173/lplates/',
    ignoreHTTPSErrors: true,
    trace: 'off',
    screenshot: 'off',
    video: 'off',
    viewport: { width: 1280, height: 720 },
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: {
    command: 'npm run dev',
    url: 'https://localhost:5173/lplates/',
    reuseExistingServer: true,
    ignoreHTTPSErrors: true,
    timeout: 120 * 1000,
  },
});
