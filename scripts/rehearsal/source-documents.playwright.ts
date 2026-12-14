import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  testMatch: ['platform-source-documents.spec.ts', 'platform-source-documents-mail.spec.ts'],
  workers: 1,
  timeout: 120_000,
  use: {
    baseURL: 'https://workspace.novamotion.localhost:14201',
    locale: 'en-US',
    viewport: { width: 1440, height: 900 },
    launchOptions: {
      args: [
        `--ignore-certificate-errors-spki-list=${process.env.DOCUMENTS_TLS_SPKI}`,
        '--no-proxy-server',
      ],
    },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
});
