import { defineConfig } from '@playwright/test';
import { join } from 'node:path';
import config from './playwright.config';

const origin = process.env.ERP4US_CATALOG_WORKSPACE_ORIGIN;
if (!origin) throw new Error('Missing disposable HTTPS Workspace origin');
const workspace = new URL(origin);
if (
  workspace.origin !== origin ||
  workspace.protocol !== 'https:' ||
  workspace.hostname !== 'workspace.novamotion.localhost' ||
  !workspace.port
) {
  throw new Error('Expected the disposable HTTPS Workspace origin with a dedicated port');
}
const identity = process.env.ERP4US_IDENTITY_DIR;
if (!identity) throw new Error('Missing disposable Preview identity directory');

// A single config replaces the loopback webServer instead of appending to it.
export default defineConfig({
  ...config,
  use: {
    ...config.use,
    baseURL: workspace.origin,
    ignoreHTTPSErrors: true, // Disposable local fixture certificate.
  },
  webServer: {
    command: [
      'npm start -- --ssl --live-reload=false --hmr=false',
      `--host 127.0.0.1 --port ${workspace.port}`,
      `--allowed-hosts=${workspace.hostname}`,
      `--ssl-cert ${JSON.stringify(join(identity, 'provider/localhost.crt'))}`,
      `--ssl-key ${JSON.stringify(join(identity, 'provider/localhost.key'))}`,
    ].join(' '),
    // The host-side readiness probe uses the published loopback address.
    url: `https://127.0.0.1:${workspace.port}`,
    ignoreHTTPSErrors: true,
    reuseExistingServer: false,
  },
});
