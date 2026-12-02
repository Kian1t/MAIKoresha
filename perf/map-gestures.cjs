// Run on a local populated map with the same PERF_SESSION and PERF_ORIGIN as map-browser.cjs.
// PERF_MID_ZOOM=1 exercises the two zoom values displayed as 55% on the large fixture.
const assert = require("node:assert/strict");
const {context, launch, origin} = require("./browser.cjs");

const repeats = Number(process.env.PERF_REPEATS || 3);
const expectedStars = Number(process.env.PERF_STARS || 1079);
const cpu = Number(process.env.PERF_CPU || 4);

function observeFrames() {
  const tasks = [];
  const observer = new PerformanceObserver(list => tasks.push(...list.getEntries()));
  observer.observe({type: "longtask"});
  let times, frame;
  function sample(time) {
    times.push(time);
    frame = requestAnimationFrame(sample);
  }
  window.gestureFrames = {
    start: () => new Promise(resolve => {
      times = [];
      requestAnimationFrame(time => { sample(time); resolve(); });
    }),
    finish: () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(time => {
      cancelAnimationFrame(frame);
      if (times.at(-1) !== time) times.push(time);
      const gaps = times.slice(1).map((next, i) => next - times[i]).sort((a, b) => a - b);
      tasks.push(...observer.takeRecords());
      const inGesture = tasks.filter(task => task.startTime < time && task.startTime + task.duration > times[0]);
      resolve({
        frames: gaps.length, p95Ms: gaps[Math.ceil(.95 * gaps.length) - 1], maxMs: gaps.at(-1),
        over50Ms: gaps.filter(ms => ms > 50).length, longTasks: inGesture.length,
      });
    }))),
  };
}

async function measure(page, name, gesture, rows) {
  await page.evaluate(() => gestureFrames.start());
  await gesture();
  const result = await page.evaluate(() => gestureFrames.finish());
  assert.ok(result.frames > 2, name + " should present multiple frames");
  rows.push({name, ...result});
}

async function overview(page) {
  await page.locator("#overview").click();
  await page.waitForTimeout(500);
  await page.waitForFunction(count => document.querySelectorAll(".map-star").length === count, expectedStars,
    {timeout: 60000});
}

async function runDevice(browser, mobile, rows) {
  const ctx = await context(browser, undefined, mobile ? {} : {
    viewport: {width: 1280, height: 800}, deviceScaleFactor: 1, isMobile: false, hasTouch: false,
  });
  try {
    await ctx.addInitScript(observeFrames);
    const page = await ctx.newPage(), cdp = await ctx.newCDPSession(page);
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(origin);
    await overview(page);
    await cdp.send("Emulation.setCPUThrottlingRate", {rate: cpu});
    const {width, height} = page.viewportSize(), x = width / 2, y = height / 2;
    const touch = (type, points) => cdp.send("Input.dispatchTouchEvent", {type, touchPoints: points});
    const point = (dx, dy, id = 1) => ({x: x + dx, y: y + dy, id});
    const tick = () => page.waitForTimeout(16);
    const scale = () => page.locator("#scale").evaluate(el => parseInt(el.textContent, 10));
    const camera = () => page.locator("#stars").evaluate(el => el.style.transform);
    async function pan(name, direction = 1) {
      const before = await camera(), start = point(-84 * direction, 0);
      await measure(page, name, async () => {
        if (mobile) await touch("touchStart", [start]);
        else { await page.mouse.move(start.x, start.y); await page.mouse.down(); }
        for (let j = 1; j <= 24; j++) {
          const p = point(direction * (-84 + j*7), direction * j);
          if (mobile) await touch("touchMove", [p]);
          else await page.mouse.move(p.x, p.y);
          await tick();
        }
        if (mobile) await touch("touchEnd", []);
        else await page.mouse.up();
      }, rows);
      assert.notEqual(await camera(), before, "Dragging should move the map");
    }

    // Both sides of the detail boundary round to 55% in the controls.
    async function midZoom() {
      await page.locator("#club-search").click();
      await page.locator("#galaxy-jump").selectOption("alumni");
      await page.waitForTimeout(450);
      await page.locator("#self-pointer").click();
      await page.waitForTimeout(450);
      const home = await scale();
      assert.ok([85, 135].includes(home), "Expected fixture home zoom, got " + home);
      // These real control steps land at 54.87% on desktop and 54.99% on mobile.
      const zoom = page.locator(home === 135 ? "#zoom-out" : "#zoom-in");
      for (let i = 0; i < 3; i++) await zoom.click();
      await page.mouse.move(x, y);
      if (home === 85) for (let i = 0; i < 9; i++) { await page.mouse.wheel(0, 90); await tick(); }
      const exactScale = () => page.evaluate(() => {
        const sky = JSON.parse(document.getElementById("galaxy-map").textContent);
        const world = Math.max(...sky.galaxies.map(g => g.x + g.w));
        return parseFloat(document.getElementById("stars").style.width) / world;
      });
      await page.waitForFunction(() => document.getElementById("scale").textContent === "55%");
      const below = await exactScale();
      assert.ok(below < .55 && below > .545);
      const device = mobile ? "touch" : "mouse";
      await pan(device + "Pan55Below");
      // One button step and two inverse wheel steps move just above the boundary.
      await page.locator("#zoom-in").click();
      await page.mouse.move(x, y);
      for (let i = 0; i < 2; i++) { await page.mouse.wheel(0, 90); await tick(); }
      await page.waitForFunction(() => document.getElementById("scale").textContent === "55%");
      const above = await exactScale();
      assert.ok(above >= .55 && above < .555);
      await pan(device + "Pan55Above", -1);
      await measure(page, device + "Cross55", async () => {
        if (mobile) await touch("touchStart", [point(-85, 0), point(85, 0, 2)]);
        else await page.mouse.move(x, y);
        for (let pair = 0; pair < 6; pair++) {
          for (const inward of [true, false]) {
            const span = inward ? 73 : 85;
            if (mobile) await touch("touchMove", [point(-span, 0), point(span, 0, 2)]);
            else await page.mouse.wheel(0, inward ? 90 : -90);
            await page.waitForFunction(smaller => (parseInt(document.getElementById("scale").textContent, 10) < 52) === smaller, inward);
          }
        }
        if (mobile) await touch("touchEnd", []);
      }, rows);
      assert.equal(await scale(), 55);
    }
    async function prepareZoom() {
      await overview(page);
      await page.locator("#zoom-in").evaluate(el => { for (let i = 0; i < 7; i++) el.click(); });
      await page.waitForTimeout(250);
      return scale();
    }

    for (let i = 0; i < repeats; i++) {
      if (process.env.PERF_MID_ZOOM) { await midZoom(); continue; }
      const initial = await prepareZoom();
      if (mobile) {
        await measure(page, "pinchOut", async () => {
          for (let pass = 0; pass < 2; pass++) {
            await touch("touchStart", [point(-85, 0), point(85, 0, 2)]);
            for (let j = 1; j <= 14; j++) {
              await touch("touchMove", [point(-85 + 4*j, 0), point(85 - 4*j, 0, 2)]);
              await tick();
            }
            await touch("touchEnd", []);
          }
        }, rows);
        assert.ok(await scale() < initial / 2);
        const buttonStart = await prepareZoom();
        const minus = await page.locator("#zoom-out").boundingBox();
        await measure(page, "minus", async () => {
          for (let j = 0; j < 7; j++) {
            await page.touchscreen.tap(minus.x + minus.width / 2, minus.y + minus.height / 2);
            await tick();
          }
        }, rows);
        assert.ok(await scale() < buttonStart / 2);
      } else {
        await page.mouse.move(x, y);
        await measure(page, "wheelOut", async () => {
          for (let j = 0; j < 15; j++) { await page.mouse.wheel(0, 90); await tick(); }
        }, rows);
        assert.ok(await scale() < initial / 2);
        assert.equal(await page.locator("#star-card").isVisible(), false, "Wheel zoom should dismiss hover previews");
      }

      await overview(page);
      await pan(mobile ? "touchPan" : "mousePan");
    }
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
}

async function main() {
  const browser = await launch(), rows = [];
  try {
    await runDevice(browser, false, rows);
    await runDevice(browser, true, rows);
    const medians = {};
    for (const name of new Set(rows.map(row => row.name))) {
      const runs = rows.filter(row => row.name === name);
      medians[name] = Object.fromEntries(Object.keys(runs[0]).filter(key => key !== "name").map(key => {
        const values = runs.map(row => row[key]).sort((a, b) => a - b);
        return [key, +((values[Math.floor((values.length - 1)/2)] + values[Math.floor(values.length/2)]) / 2).toFixed(1)];
      }));
    }
    console.log(JSON.stringify({version: browser.version(), expectedStars, cpu, repeats, medians, rows}));
  } finally { await browser.close(); }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
