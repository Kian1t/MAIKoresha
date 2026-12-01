// Run through python -m perf.graph --browser so the session belongs to the graph fixture.
const assert = require("node:assert/strict");
const { context, launch, origin } = require("./browser.cjs");

async function cpuTimes(cdp) {
  const {metrics} = await cdp.send("Performance.getMetrics");
  return Object.fromEntries(metrics.map(({name, value}) => [name, value * 1000]));
}

async function clickUntil(page, cdp, selector, condition) {
  // Start at the delivered input event. Sample rendered DOM on animation frames.
  const control = page.locator(selector);
  await control.evaluate(node => node.addEventListener("click", () => {
    window.graphClick = performance.now();
  }, {capture: true, once: true}));
  await control.scrollIntoViewIfNeeded();
  const before = await cpuTimes(cdp);
  await control.click();
  const end = await page.waitForFunction(condition);
  const after = await cpuTimes(cdp);
  const result = {elapsed_ms: Math.round(await end.jsonValue())};
  for (const name of ["TaskDuration", "ScriptDuration", "LayoutDuration", "RecalcStyleDuration"]) {
    assert.ok(Number.isFinite(after[name]) && after[name] >= before[name]);
    result[name] = Number((after[name] - before[name]).toFixed(2));
  }
  return result;
}

async function choose(page, cdp, mode, distance, name, condition) {
  await page.locator("#connection-mode").selectOption(mode);
  await page.locator("#circle-distance").fill(String(distance));
  await page.locator("#circle-distance").press("Tab");
  await page.locator("#connection-person-query").fill(name);
  return clickUntil(page, cdp, `#connection-person-results button:text-is("${name}")`, condition);
}

async function run(page, cdp) {
  await page.goto(origin + "/?search=1&distance=3");
  await page.waitForFunction(() => document.querySelector(".map-catalog") &&
    !document.querySelector("#catalog-results").hasAttribute("aria-busy"));
  const from = await clickUntil(page, cdp, "#map-mode [data-mode=connections]", () =>
    document.querySelector("#connection-summary").textContent.includes("3 рукопожатия · Участников: 3") &&
    performance.now() - window.graphClick);
  const via = await choose(page, cdp, "via", 5, "Граф 10", () =>
    document.querySelector("#connection-summary").textContent.includes("5 рукопожатий · Участников: 4") &&
    performance.now() - window.graphClick);
  const to = await choose(page, cdp, "to", 12, "Граф 11", () =>
    document.querySelector("#connection-summary").textContent.includes("Кратчайших путей: 27") &&
    document.querySelector("#connection-steps li:last-child")?.textContent.includes("Граф 11") &&
    performance.now() - window.graphClick);
  await page.locator(".search-close").click();
  const first = await clickUntil(page, cdp, "#more-path-variants", () =>
    document.querySelector("#path-variant").options.length === 19 && performance.now() - window.graphClick);
  const next = await clickUntil(page, cdp, "#more-path-variants", () =>
    document.querySelector("#path-variant").options.length === 28 && performance.now() - window.graphClick);
  await page.locator("#path-variant").selectOption("27");
  const steps = page.locator("#connection-steps li");
  assert.equal(await steps.count(), 5);
  assert.match(await steps.last().textContent(), /Граф 10.*Граф 11.*\+1/);
  return {from, via, to, variants_1: first, variants_2: next};
}

async function checkRecovery(page) {
  const steps = page.locator("#connection-steps li");
  assert.ok((await steps.allTextContents()).every(text => text.includes("+1") && text.includes("Общий проект")));
  const fit = page.locator("#fit-path");
  if (await fit.isVisible()) await fit.click();
  await page.waitForFunction(() => {
    const textIds = new Set([...document.querySelectorAll("#connection-steps li > a")]
      .map(link => new URL(link.href).pathname.split("/")[2]));
    const stars = [...document.querySelectorAll("#stars .map-star.highlight:not([hidden])")];
    return textIds.size === 6 && stars.length === textIds.size && stars.every(star => textIds.has(star.dataset.person));
  }, null, {timeout: 10000});
  await page.locator("#club-search").click();
  await page.locator("#connection-type").selectOption("groups");
  await page.waitForFunction(() => document.querySelector("#connection-summary").textContent.includes("Не нашли путь"));
  await page.route(url => url.pathname === "/map/connections/", route => route.fulfill({status: 503}), {times: 1});
  await page.locator("#connection-type").selectOption("projects");
  await page.waitForFunction(() => document.querySelector("#connection-summary").textContent.includes("Не удалось загрузить"));
  await page.locator(".search-close").click();
  await page.locator("#retry-path").click();
  await page.waitForFunction(() => document.querySelector("#connection-status").textContent.includes("Кратчайших путей: 27"));
}

function medians(runs) {
  const result = {};
  for (const [step, metrics] of Object.entries(runs[0])) {
    result[step] = {};
    for (const name of Object.keys(metrics)) {
      const sorted = runs.map(row => row[step][name]).sort((a, b) => a - b);
      const middle = Math.floor(sorted.length / 2);
      result[step][name] = sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
    }
  }
  return result;
}

(async () => {
  const browser = await launch();
  try {
    const ctx = await context(browser);
    const page = await ctx.newPage();
    const cdp = await ctx.newCDPSession(page);
    await cdp.send("Performance.enable");
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const runs = [];
    for (let i = 0; i < Number(process.env.PERF_REPEATS || 5) + 1; i++) {
      const sample = await run(page, cdp);
      if (i) runs.push(sample);
    }
    await checkRecovery(page);
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({version: browser.version(), medians: medians(runs), runs}));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
