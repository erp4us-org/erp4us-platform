import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  testMatch: 'platform-workspace-shortage.spec.ts',
  workers: 1,
  timeout: 150_000,
  use: {
    baseURL: 'https://workspace.novamotion.localhost:14201',
    locale: 'en-US',
    launchOptions: {
      args: [
        `--ignore-certificate-errors-spki-list=${process.env.SHORTAGE_TLS_SPKI}`,
        '--no-proxy-server',
      ],
    },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
});
