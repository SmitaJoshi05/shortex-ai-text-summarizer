// Requires a running tests/browser_preview.py fixture and Playwright Chromium.
// Optional CHROMIUM_PATH points to an installed Chromium binary.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");

(async () => {
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {}),
  });
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      acceptDownloads: true, permissions: ["clipboard-read", "clipboard-write"],
    });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const base = "http://127.0.0.1:8765";
    await page.goto(base);
    await page.getByRole("link", { name: "Start summarizing" }).click();
    await page.locator("#text").fill("Solar panels save energy. The library published data.");
    assert.match(await page.locator("#input-count").innerText(), /8 words/);
    await page.getByRole("radio", { name: /Short/ }).check();
    await page.getByRole("button", { name: "Generate summary" }).click();
    await page.waitForSelector("#summary");
    const summary = await page.locator("#summary").inputValue();
    await page.getByRole("button", { name: "Copy text" }).click();
    await page.waitForFunction(() => document.querySelector("#export-status").textContent.includes("Copied"));
    assert.equal(await page.evaluate(() => navigator.clipboard.readText()), summary);
    let pending = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download TXT" }).click();
    assert.equal(await fs.readFile(await (await pending).path(), "utf8"), summary);

    await page.getByRole("link", { name: "Sign up", exact: true }).click();
    await page.getByLabel("Email address").fill("browser-" + Date.now() + "@example.com");
    await page.getByLabel("Password", { exact: true }).fill("synthetic-password-123");
    await page.getByRole("button", { name: "Sign up" }).click();
    await page.waitForURL("**/dashboard");
    await page.getByRole("link", { name: "New summary" }).click();
    await page.locator("#text").fill("A second synthetic source document.");
    await page.getByLabel("Save the generated summary").check();
    await page.getByRole("button", { name: "Generate summary" }).click();
    await page.waitForSelector("#summary");
    await page.getByRole("link", { name: "View history" }).click();
    await page.getByLabel("Search saved summaries").fill("solar");
    await page.getByRole("button", { name: "Apply" }).click();
    await page.waitForSelector(".history-item");
    await page.getByRole("link", { name: "View", exact: true }).click();
    await page.waitForURL("**/history/*");
    pending = page.waitForEvent("download");
    await page.getByRole("link", { name: "Download TXT" }).click();
    assert.equal(await fs.readFile(await (await pending).path(), "utf8"), summary);
    await page.getByRole("button", { name: "Delete summary", exact: true }).click();
    assert.equal(await page.locator('input[name="confirm"]').evaluate(e => e.validity.valueMissing), true);
    await page.getByLabel("Confirm deletion of this summary").check();
    await page.getByRole("button", { name: "Delete summary", exact: true }).click();
    await page.waitForURL("**/dashboard");
    assert.match(await page.locator("main").innerText(), /No saved summaries/);
    await page.setViewportSize({ width: 390, height: 844 });
    for (const path of ["/dashboard", "/", "/summarize", "/login"]) {
      await page.goto(base + path);
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path + " overflows");
    }
    assert.deepEqual(errors, []);
    console.log("Shortex browser workflow passed.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
