import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: '.',
  outputDir: 'test-results',
  workers: 1,
  use: { ignoreHTTPSErrors: true, locale: 'en-US', serviceWorkers: 'block' },
});
