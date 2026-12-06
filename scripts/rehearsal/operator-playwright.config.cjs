const { defineConfig } = require('@playwright/test');

module.exports = defineConfig({
  testDir: './tests',
  testMatch: 'platform-operator-journey.spec.ts',
  workers: 1,
  timeout: 90_000,
  use: {
    baseURL: 'http://127.0.0.1:4200',
    locale: 'en-US',
    launchOptions: {
      args: [
        `--proxy-server=${process.env.PLATFORM_OPERATOR_SOCKS}`,
        '--proxy-bypass-list=<-loopback>',
        `--ignore-certificate-errors-spki-list=${process.env.PLATFORM_OPERATOR_SPKI}`,
      ],
    },
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
});
