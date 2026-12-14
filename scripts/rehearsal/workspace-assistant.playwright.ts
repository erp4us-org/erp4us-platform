import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  testMatch: [
    'platform-workspace-assistant.spec.ts',
    'platform-source-model-routing.spec.ts',
    'platform-source-partial-fulfillment.spec.ts',
    'platform-source-kanban.spec.ts',
  ],
  workers: 1,
  timeout: 120_000,
  use: {
    baseURL: 'https://workspace.novamotion.localhost:14201',
    locale: 'en-US',
    viewport: { width: 1440, height: 900 },
    launchOptions: {
      args: [
        `--ignore-certificate-errors-spki-list=${process.env.ASSISTANT_TLS_SPKI}`,
        '--no-proxy-server',
      ],
    },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
});
