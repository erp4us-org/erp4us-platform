import { defineConfig } from '@playwright/test';
import { join } from 'node:path';
import config from './playwright.config';

const origin = 'https://workspace.novamotion.localhost:4200';
const identity = process.env.ERP4US_IDENTITY_DIR;
if (!identity) throw new Error('Missing disposable Preview identity directory');

export default defineConfig(config, {
  use: {
    baseURL: origin,
    ignoreHTTPSErrors: true, // Disposable local fixture certificate.
  },
  webServer: {
    command: [
      'npm start -- --ssl --live-reload=false --hmr=false',
      '--allowed-hosts=workspace.novamotion.localhost',
      `--ssl-cert ${JSON.stringify(join(identity, 'provider/localhost.crt'))}`,
      `--ssl-key ${JSON.stringify(join(identity, 'provider/localhost.key'))}`,
    ].join(' '),
    // The host-side readiness probe uses the published loopback address.
    url: 'https://127.0.0.1:4200',
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
  },
});
