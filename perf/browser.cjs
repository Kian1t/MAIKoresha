// Local browser benchmarks. Install playwright, then run "npx playwright install chromium".
const assert = require("node:assert/strict");
const { readdir, readFile } = require("node:fs/promises");
const { join } = require("node:path");
const { chromium } = require("playwright");

const origin = new URL(process.env.PERF_ORIGIN || "http://127.0.0.1:8000").origin;
assert.ok(["localhost", "127.0.0.1", "[::1]"].includes(new URL(origin).hostname),
  "Run only against a local test instance");

function launch() {
  return chromium.launch({channel: process.env.PERF_BROWSER_CHANNEL || undefined, headless: true});
}

async function context(browser, storageState, options = {}) {
  const ctx = await browser.newContext({
    viewport: {width: 390, height: 844}, deviceScaleFactor: 2, isMobile: true, hasTouch: true,
    locale: "ru-RU", storageState, ...options,
  });
  if (!storageState && process.env.PERF_SESSION) await ctx.addCookies([{
    url: origin, name: process.env.PERF_COOKIE_NAME || "mai_demo_sessionid", value: process.env.PERF_SESSION,
  }]);
  return ctx;
}

async function login(page, email) {
  const mailDir = process.env.PERF_MAIL_DIR || ".local-mail-demo";
  await page.goto(origin + "/login/");
  await page.locator("input[name=email]").fill(email);
  const earlier = new Set(await readdir(mailDir).catch(error => {
    if (error.code === "ENOENT") return [];
    throw error;
  }));
  const personalCode = page.getByRole("button", {name: "Войти по коду из письма", exact: true});
  if (await personalCode.isVisible()) await personalCode.click();
  else await page.getByRole("button", {name: "Получить код", exact: true}).click();
  await page.locator("input[name=code]").waitFor();
  let code;
  for (const file of await readdir(mailDir)) {
    if (earlier.has(file)) continue;
    const message = await readFile(join(mailDir, file), "utf8");
    if (!message.includes("To: " + email)) continue;
    const body = message.split(/\r?\n\r?\n/).slice(1).join("\n");
    const decoded = /Content-Transfer-Encoding: base64/i.test(message)
      ? Buffer.from(body.split(/^[-]{10,}/m)[0], "base64").toString("utf8") : body;
    code = decoded.match(/:\s*(\d{6})\b/)?.[1];
    if (code) break;
  }
  assert.ok(code, "Expected a new file-backed login message to the fixture address");
  await page.locator("input[name=code]").fill(code);
  await page.locator("form button[type=submit]").first().evaluate(button => {
    sessionStorage.setItem("perf-submit-time", performance.timeOrigin + performance.now());
    button.click();
  });
  await page.waitForURL(origin + "/");
  return page.evaluate(() => Number(sessionStorage.getItem("perf-submit-time")));
}

module.exports = {context, launch, login, origin};
