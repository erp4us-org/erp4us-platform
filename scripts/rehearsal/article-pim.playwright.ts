import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  testMatch: 'platform-article-pim.spec.ts',
  workers: 1,
  timeout: 120_000,
  use: {
    baseURL: 'https://workspace.novamotion.localhost:14201',
    locale: 'en-US',
    launchOptions: {
      args: [
        `--ignore-certificate-errors-spki-list=${process.env.PIM_TLS_SPKI}`,
      ],
    },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
});
