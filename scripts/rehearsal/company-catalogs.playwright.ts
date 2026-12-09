import { defineConfig } from '@playwright/test';
import { join } from 'node:path';
import config from './playwright.config';

const origin = 'https://127.0.0.1:4200';
const identity = process.env.ERP4US_IDENTITY_DIR;
if (!identity) throw new Error('Missing disposable Preview identity directory');

export default defineConfig(config, {
  use: { baseURL: origin },
  webServer: {
    command: [
      'npm start -- --ssl --live-reload=false --hmr=false',
      `--ssl-cert ${JSON.stringify(join(identity, 'provider/localhost.crt'))}`,
      `--ssl-key ${JSON.stringify(join(identity, 'provider/localhost.key'))}`,
    ].join(' '),
    url: origin,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
  },
});
