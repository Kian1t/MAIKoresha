// Run through python -m perf.graph --browser so the session belongs to the graph fixture.
const assert = require("node:assert/strict");
const { context, launch, origin } = require("./browser.cjs");

async function clickUntil(page, selector, condition) {
  // Start at the delivered input event. Sample rendered DOM on animation frames.
  await page.locator(selector).evaluate(node => node.addEventListener("click", () => {
    window.graphClick = performance.now();
  }, {capture: true, once: true}));
  await page.locator(selector).click();
  const end = await page.waitForFunction(condition);
  return Math.round(await end.jsonValue());
}

async function choose(page, mode, distance, name, condition) {
  await page.locator("#connection-mode").selectOption(mode);
  await page.locator("#circle-distance").fill(String(distance));
  await page.locator("#circle-distance").press("Tab");
  await page.locator("#connection-person-query").fill(name);
  return clickUntil(page, `#connection-person-results button:text-is("${name}")`, condition);
}

async function run(page) {
  await page.goto(origin + "/?search=1&distance=3");
  await page.waitForFunction(() => document.querySelector(".map-catalog") &&
    !document.querySelector("#catalog-results").hasAttribute("aria-busy"));
  const from = await clickUntil(page, "#map-mode [data-mode=connections]", () =>
    document.querySelector("#connection-summary").textContent.includes("3 рукопожатия · Участников: 3") &&
    performance.now() - window.graphClick);
  const via = await choose(page, "via", 5, "Граф 10", () =>
    document.querySelector("#connection-summary").textContent.includes("5 рукопожатий · Участников: 4") &&
    performance.now() - window.graphClick);
  const to = await choose(page, "to", 12, "Граф 11", () =>
    document.querySelector("#connection-summary").textContent.includes("Кратчайших путей: 27") &&
    document.querySelector("#connection-steps li:last-child")?.textContent.includes("Граф 11") &&
    performance.now() - window.graphClick);
  await page.locator(".search-close").click();
  const first = await clickUntil(page, "#more-path-variants", () =>
    document.querySelector("#path-variant").options.length === 19 && performance.now() - window.graphClick);
  const next = await clickUntil(page, "#more-path-variants", () =>
    document.querySelector("#path-variant").options.length === 28 && performance.now() - window.graphClick);
  await page.locator("#path-variant").selectOption("27");
  const steps = page.locator("#connection-steps li");
  assert.equal(await steps.count(), 5);
  assert.match(await steps.last().textContent(), /Граф 10.*Граф 11.*\+1/);
  return {from, via, to, variants_1: first, variants_2: next};
}

async function checkRecovery(page) {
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

(async () => {
  const browser = await launch();
  try {
    const ctx = await context(browser);
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const runs = [];
    for (let i = 0; i < Number(process.env.PERF_REPEATS || 5) + 1; i++) {
      const sample = await run(page);
      if (i) runs.push(sample);
    }
    await checkRecovery(page);
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({version: browser.version(), runs}));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
