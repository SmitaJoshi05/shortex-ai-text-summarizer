// Run tests/browser_preview.py first (synthetic inference, temporary DB).
// Optional CHROMIUM_PATH for an existing Playwright-compatible browser.
const { chromium } = require("playwright");
const fs = require("node:fs");
const assert = require("node:assert/strict");

(async () => {
  const options = { headless: true };
  if (process.env.CHROMIUM_PATH) options.executablePath = process.env.CHROMIUM_PATH;
  const browser = await chromium.launch(options);
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const base = "http://127.0.0.1:8765";
    const target = "docs/screenshots";
    fs.mkdirSync(target, { recursive: true });
    await page.goto(base);
    await page.screenshot({ path: target + "/landing.png", fullPage: true });
    await page.getByRole("link", { name: "Sign up", exact: true }).click();
    await page.getByLabel("Email address").fill("synthetic-preview@example.com");
    await page.getByLabel("Password", { exact: true }).fill("synthetic-preview-password");
    await page.getByRole("button", { name: "Sign up" }).click();
    await page.waitForURL("**/dashboard");
    await page.getByRole("link", { name: "New summary" }).click();
    await page.locator("#text").fill("The city library installed rooftop solar panels to reduce electricity costs. Staff monitored daily consumption over several months and compared the figures with earlier records. Electricity purchased from the grid decreased. The library team presented the findings to the city council and suggested energy-saving improvements for other public buildings.");
    await page.getByLabel("Save the generated summary").check();
    await page.getByRole("button", { name: "Generate summary" }).click();
    await page.waitForSelector("#summary");
    assert((await page.locator("#summary").inputValue()).includes("solar"));
    await page.screenshot({ path: target + "/workspace.png", fullPage: true });
    await page.getByRole("link", { name: "View history" }).click();
    await page.waitForURL("**/dashboard");
    await page.screenshot({ path: target + "/history.png", fullPage: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(base + "/summarize");
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.screenshot({ path: target + "/mobile.png", fullPage: true });
    console.log("Captured real UI with synthetic inference fixture; no private data.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
