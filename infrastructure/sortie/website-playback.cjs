const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { chromium } = require("playwright-core");

async function main() {
  const url = "http://127.0.0.1:4321";
  const server = spawn(
    process.execPath,
    [
      "node_modules/astro/bin/astro.mjs",
      "preview",
      "--ignore-lock",
      "--host",
      "127.0.0.1",
      "--port",
      "4321",
    ],
    { stdio: "inherit" },
  );
  let browser;
  try {
    let response;
    for (let attempt = 0; attempt < 30; attempt++) {
      response = await fetch(`${url}/demos/`, {
        signal: AbortSignal.timeout(1000),
      }).catch(() => undefined);
      if (response?.ok) break;
      assert.equal(server.exitCode, null, "Astro preview exited before starting");
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
    assert(response?.ok, "Astro preview did not serve /demos/");

    browser = await chromium.launch();
    const page = await browser.newPage();
    for (const locale of ["", "/de"]) {
      await page.goto(`${url}${locale}/demos/`);
      for (const recording of ["global-article-search-v1", "manual-purchase-draft-v1"]) {
        const video = page.locator("video").filter({
          has: page.locator(`source[src$="/${recording}/walkthrough.webm"]`),
        });
        assert.equal(await video.count(), 1, `${locale}: missing ${recording}`);
        assert(await video.evaluate((element) => element.controls));
        await video.evaluate((element) => {
          element.muted = true;
          // The polling assertion below also fails if playback is rejected.
          void element.play().catch(() => {});
        });
        await page.waitForFunction(
          (element) => element.currentTime > 0.25 && element.videoWidth > 0 && !element.error,
          await video.elementHandle(),
          { timeout: 10000 },
        );
        await video.evaluate((element) => element.pause());
        console.log(`${locale || "/"}: played ${recording}`);
      }
    }
  } finally {
    server.kill();
    await browser?.close();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
