// PERF_ORIGIN, PERF_SESSION (or PERF_LOGIN_EMAIL with file mail), PERF_REPEATS.
const assert = require("node:assert/strict");
const { context, launch, login, origin } = require("./browser.cjs");

// Sample from the page clock, independently of automation and "load" events.
// Hit-test the rendered button and verify its click opens this person's card.
function observeMap() {
  const tasks = [];
  new PerformanceObserver(list => {
    tasks.push(...list.getEntries().map(e => ({start: e.startTime, duration: e.duration})));
  }).observe({type: "longtask", buffered: true});
  window.mapBench = {tasks, frames: [], drawTimes: [], sampling: false, redraws: 0};
  window.addEventListener("pagereveal", event => {
    if (event.viewTransition) {
      mapBench.transitionStart = performance.now();
      event.viewTransition.finished.then(() => { mapBench.transitionEnd = performance.now(); });
    }
  });
  const clear = CanvasRenderingContext2D.prototype.clearRect;
  CanvasRenderingContext2D.prototype.clearRect = function(...args) {
    if (this.canvas.id === "connections") {
      mapBench.redraws++;
      mapBench.firstDraw ??= performance.now();
    }
    return clear.apply(this, args);
  };
  const nativeFrame = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = callback => nativeFrame(time => {
    if (!mapBench.sampling) return callback(time);
    const start = performance.now(), before = mapBench.redraws;
    callback(time);
    if (mapBench.redraws !== before) mapBench.drawTimes.push(performance.now() - start);
  });
  function frame(t) {
    if (mapBench.sampling) mapBench.frames.push(t);
    if (!mapBench.ready) {
      for (const button of document.querySelectorAll(".map-star:not([hidden])")) {
        const rect = button.getBoundingClientRect();
        const hit = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
        if (hit?.closest(".map-star") !== button) continue;
        const ready = performance.now();
        button.dispatchEvent(new MouseEvent("click", {bubbles: true, detail: 1}));
        const card = document.querySelector("#star-card:not([hidden])");
        if (!card || !card.querySelector("h2").textContent ||
            !card.querySelector(".card-profile").href.endsWith("/" + button.dataset.person + "/")) continue;
        const resources = performance.getEntriesByType("resource").filter(e =>
          e.name.startsWith(location.origin + "/") && e.responseEnd <= ready);
        const nav = performance.getEntriesByType("navigation")[0];
        const scripts = resources.filter(e => e.initiatorType === "script");
        mapBench.navigation = {
          redirectEnd: nav.redirectEnd, fetchStart: nav.fetchStart, dnsEnd: nav.domainLookupEnd,
          connectEnd: nav.connectEnd, requestStart: nav.requestStart,
          htmlStart: nav.responseStart, htmlEnd: nav.responseEnd,
          scriptsEnd: Math.max(0, ...scripts.map(e => e.responseEnd)),
          domReady: nav.domContentLoadedEventEnd, firstDraw: mapBench.firstDraw || 0,
          transitionStart: mapBench.transitionStart || 0, transitionEnd: mapBench.transitionEnd || 0,
          click: ready,
        };
        mapBench.ready = {
          ready, timestamp: performance.timeOrigin + ready, ttfb: nav.responseStart - nav.requestStart,
          htmlBytes: nav.encodedBodySize,
          skyBytes: new TextEncoder().encode(document.querySelector("#galaxy-map").textContent).length,
          completedRequests: resources.length + 1,
          completedBytes: resources.reduce((s, e) => s + e.transferSize, nav.transferSize),
        };
        card.querySelector(".card-close").click();
        break;
      }
    }
    if (!mapBench.ready || mapBench.sampling) requestAnimationFrame(frame);
  }
  mapBench.startFrames = () => {
    mapBench.frames = []; mapBench.drawTimes = []; mapBench.sampling = true; requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
}

const median = values => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(values.length / 2);
  return values.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

async function motion(page, cdp) {
  const metrics = async () => Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map(m => [m.name, m.value]));
  const before = await metrics();
  await page.evaluate(() => mapBench.startFrames());
  const tap = async (type, x, y) => cdp.send("Input.dispatchTouchEvent", {
    type, touchPoints: type === "touchEnd" ? [] : [{x, y, id: 1}],
  });
  for (let turn = 0; turn < 2; turn++) {
    await page.locator("#zoom-in").tap();
    await page.locator("#zoom-in").tap();
    const direction = turn ? -1 : 1;
    await tap("touchStart", 195 - direction * 84, 412);
    for (let i = 1; i <= 21; i++) {
      await tap("touchMove", 195 - direction * 84 + direction * i * 8, 412 + i);
      await page.waitForTimeout(12);
    }
    await tap("touchEnd");
  }
  const after = await metrics();
  const samples = await page.evaluate(() => {
    mapBench.sampling = false;
    const frames = mapBench.frames;
    return {
      delta: frames.slice(1).map((t, i) => t - frames[i]),
      drawTimes: mapBench.drawTimes,
      longTasks: mapBench.tasks.filter(e => e.start >= frames[0] && e.start < frames.at(-1)).length,
      regions: performance.getEntriesByType("resource").filter(e => e.name.includes("/map/stars/?")).length,
      portraits: document.querySelectorAll(".star-portrait.ready").length,
    };
  });
  assert.ok(samples.delta.length, "Expected animation frames during touch drag");
  return {
    frameMs: median(samples.delta), framesOver32ms: samples.delta.filter(d => d > 32).length,
    drawMs: median(samples.drawTimes),
    frames: samples.delta.length, longTasks: samples.longTasks, regionResponses: samples.regions,
    portraits: samples.portraits, scriptMs: (after.ScriptDuration - before.ScriptDuration) * 1000,
    layoutMs: (after.LayoutDuration - before.LayoutDuration) * 1000,
  };
}

async function waitReady(page) {
  await page.waitForFunction(() => window.mapBench?.ready);
  return page.evaluate(() => mapBench.ready);
}

async function configure(page) {
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  await cdp.send("Network.enable");
  await cdp.send("Network.emulateNetworkConditions", {
    offline: false, latency: 30, downloadThroughput: 1_500_000, uploadThroughput: 625_000,
  });
  await cdp.send("Emulation.setCPUThrottlingRate", {rate: 4});
  return cdp;
}

async function checkMap(browser, state) {
  const ctx = await context(browser, state);
  try {
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    let failed;
    await page.route("**/map/stars/?*", route => {
      if (failed) return route.continue();
      failed = route.request().url();
      return route.fulfill({status: 503, body: "Temporary failure in local check"});
    });
    await page.goto(origin);
    const own = page.locator(".map-star.self");
    await own.tap();
    assert.ok(await page.locator("#star-card").isVisible());
    await page.locator(".card-close").tap();
    await page.locator("#retry-sky").waitFor();
    const recovered = page.waitForResponse(r => r.url() === failed && r.ok());
    await page.locator("#retry-sky").tap();
    await recovered;
    const position = () => own.evaluate(el => {
      const {x, y} = el.getBoundingClientRect();
      return [x, y].map(n => n.toFixed(1)).join(",");
    });
    const initial = await position();
    await page.locator("#club-search").tap();
    await page.locator("#map-filters input[name=q]").fill("no-such-map-benchmark-person");
    await page.locator("#catalog-results .no-matches").waitFor({state: "attached"});
    assert.equal(await position(), initial, "Changing a filter moved the camera");
    await page.locator("#galaxy-jump").selectOption("alumni");
    await page.locator("#self-pointer").waitFor();
    await page.waitForTimeout(450);
    await page.locator("#self-pointer").tap();
    await page.waitForFunction(expected => {
      const el = document.querySelector(".map-star.self");
      const {x, y} = el.getBoundingClientRect();
      return !el.hidden && [x, y].map(n => n.toFixed(1)).join(",") === expected;
    }, initial);
    await page.locator("#overview").tap();
    await page.waitForFunction(() => {
      const sky = JSON.parse(document.querySelector("#galaxy-map").textContent);
      return document.querySelectorAll(".map-star").length === sky.galaxies
        .flatMap(g => g.clusters).reduce((n, c) => n + c.count, 0);
    }, null, {timeout: 60000});
    const requests = [];
    page.on("request", r => { if (r.url().includes("/map/stars/?")) requests.push(r.url()); });
    await page.locator("#club-search").tap();
    await page.locator("#galaxy-jump").selectOption("alumni");
    await page.waitForTimeout(450);
    await page.locator("#self-pointer").tap();
    await page.waitForTimeout(450);
    assert.deepEqual(requests, [], "Revisiting a completed region requested its page twice");
    const zoom = async id => { for (let i = 0; i < 4; i++) await page.locator(id).tap(); };
    await zoom("#zoom-in");
    const portrait = page.locator(".map-star:not([hidden]) .star-portrait.ready").first();
    await portrait.waitFor();
    assert.ok(await portrait.evaluate(img => {
      const photo = img.getBoundingClientRect(), star = img.parentElement.getBoundingClientRect();
      return Math.hypot(photo.x + photo.width/2 - star.x - star.width/2,
        photo.y + photo.height/2 - star.y - star.height/2) < 1;
    }), "A portrait must stay centered in its star button");
    const loadedPhotos = new Set(await page.locator(".star-portrait.ready").evaluateAll(images => images.map(i => i.src)));
    const repeats = [];
    page.on("request", r => { if (loadedPhotos.has(r.url())) repeats.push(r.url()); });
    await zoom("#zoom-out");
    await zoom("#zoom-in");
    await page.waitForTimeout(250);
    assert.deepEqual(repeats, [], "Zooming back to a decoded portrait refetched it");
    if (await page.locator(".map-star").count() > 250) {
      await page.locator("#reset-map-mode").tap();
      await page.locator("#overview").tap();
      await page.waitForTimeout(500);
      const pickStar = () => page.evaluate(() => {
        let picked, minimum = Infinity;
        for (const button of document.querySelectorAll(".map-star:not(.self):not([hidden])")) {
          const r = button.getBoundingClientRect();
          const x = Math.round(r.x + r.width / 2), y = Math.round(r.y + r.height / 2);
          if (x <= 25 || x >= innerWidth - 60 || y <= 120 || y >= innerHeight - 80 ||
              document.elementFromPoint(x, y)?.closest(".map-star") !== button) continue;
          const overlaps = document.elementsFromPoint(x, y).filter(el => el.matches(".map-star")).length;
          if (overlaps < minimum) { picked = {x, y, id: button.dataset.person}; minimum = overlaps; }
          if (minimum === 1) break;
        }
        return picked;
      });
      const selected = await pickStar();
      await page.touchscreen.tap(selected.x, selected.y);
      assert.ok(await page.locator("#star-card").isVisible());
      // The detail response expands and repositions the card. Choose the drag origin after that layout.
      await page.waitForFunction(() => document.querySelector(".card-relations").textContent !== "Загружаем связи…");
      const cdp = await ctx.newCDPSession(page);
      const touch = (type, points) => cdp.send("Input.dispatchTouchEvent", {type, touchPoints: points});
      async function startDrag(from, to) {
        const before = await page.locator("#stars").evaluate(el => el.style.transform);
        await touch("touchStart", [from]);
        await touch("touchMove", [to]);
        await page.waitForFunction(previous => document.getElementById("stars").style.transform !== previous, before);
      }
      const empty = await page.evaluate(() => {
        for (let y = 130; y < innerHeight - 80; y += 24) {
          for (let x = 35; x < innerWidth - 65; x += 24) {
            if ([x - 12, x, x + 24].every(px => ["stars", "connections", "star-stage"]
              .includes(document.elementFromPoint(px, y)?.id))) return {x, y, id: 1};
          }
        }
      });
      assert.ok(empty, "Expected exposed map background beside the pinned card");
      await startDrag(empty, {...empty, x: empty.x + 14});
      assert.equal(await page.locator("#star-card").isVisible(), false);
      await touch("touchEnd", []);
      const start = await pickStar();
      assert.ok(start);
      const a = {x: start.x + 18, y: start.y, id: 1};
      const b = {x: start.x + 42, y: start.y + 12, id: 2};
      await startDrag({x: start.x, y: start.y, id: 1}, a);
      const hit = await page.evaluate(({x, y}) => ({
        top: document.elementFromPoint(x, y)?.closest(".map-star")?.dataset.person,
        buttons: document.elementsFromPoint(x, y).filter(el => el.matches(".map-star")).map(el => el.dataset.person),
      }), a);
      assert.ok(hit.top && hit.buttons.includes(start.id), "Moved button should remain under the finger: " + JSON.stringify({start, hit}));
      assert.equal(await page.locator("#star-card").isVisible(), false);
      const initialScale = await page.locator("#scale").textContent();
      await touch("touchStart", [a, b]);
      await touch("touchMove", [a, {...b, x: b.x + 8}]);
      await page.waitForFunction(value => document.querySelector("#scale").textContent !== value, initialScale);
      const firstButton = page.locator(".map-star:not([hidden])").first();
      await firstButton.focus();
      const firstId = await firstButton.getAttribute("data-person");
      await page.keyboard.press("Tab");
      const nextId = await page.evaluate(() => document.activeElement?.dataset.person);
      assert.ok(nextId && nextId !== firstId, "Tab should reach the next star while pinching");
      await touch("touchEnd", []);
      assert.ok(await page.locator(".map-star:visible").count());
      for (const [command, eventName] of [["touchEnd", "pointerup"], ["touchCancel", "pointercancel"]]) {
        const again = await pickStar();
        await startDrag({x: again.x, y: again.y, id: 1}, {x: again.x + 14, y: again.y, id: 1});
        await page.evaluate(type => {
          window.mapReleased = false;
          window.addEventListener(type, event => {
            window.mapReleased = [...document.querySelectorAll(".map-star:not(.self):not([hidden])")].some(button => {
              const rect = button.getBoundingClientRect();
              const x = rect.x + rect.width / 2, y = rect.y + rect.height / 2;
              return Math.hypot(x - event.clientX, y - event.clientY) >= 30 &&
                document.elementFromPoint(x, y)?.closest(".map-star") === button;
            });
          }, {once: true});
        }, eventName);
        await touch(command, []);
        assert.equal(await page.evaluate(() => window.mapReleased), true, "Stars should be hit-testable during " + eventName);
      }
      const next = await pickStar();
      await page.evaluate(() => {
        window.mapTapTargets = {};
        for (const type of ["pointerdown", "click"]) document.addEventListener(type, event => {
          if (event.isTrusted) window.mapTapTargets[type] = event.target.closest(".map-star")?.dataset.person;
        }, {capture: true, once: true});
      });
      await page.touchscreen.tap(next.x, next.y);
      assert.ok(await page.locator("#star-card").isVisible(), "A fresh tap after cancellation should open a card");
      // Touch target adjustment in a crowded group can choose a neighbour of the pixel hit.
      const {pointerdown, click} = await page.evaluate(() => window.mapTapTargets);
      assert.ok(pointerdown && click, "A fresh touch and its click should target native star buttons");
      assert.ok((await page.locator(".card-profile").getAttribute("href")).endsWith("/" + click + "/"));

      await page.locator(".card-close").tap();
      await page.locator("#overview").tap();
      await page.waitForTimeout(500);
      async function checkPaintedTargets() {
        const {bright, total} = await page.evaluate(() => {
          const canvas = document.getElementById("connections"), rect = canvas.getBoundingClientRect();
          const pixels = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height).data;
          let bright = 0, total = 0;
          for (const el of document.querySelectorAll(".map-star:not(.self):not([hidden])")) {
            const box = el.getBoundingClientRect();
            const x = Math.floor((box.x + box.width/2 - rect.left) * canvas.width / rect.width);
            const y = Math.floor((box.y + box.height/2 - rect.top) * canvas.height / rect.height);
            if (x < 0 || y < 0 || x >= canvas.width || y >= canvas.height) continue;
            const i = 4 * (y * canvas.width + x);
            if (Math.min(pixels[i], pixels[i+1], pixels[i+2], pixels[i+3]) > 150) bright++;
            total++;
          }
          return {bright, total};
        });
        assert.ok(total > 8 && bright >= .95 * total, `Expected painted stars at their hit targets (${bright}/${total})`);
      }
      await startDrag({x: 65, y: 420, id: 1}, {x: 95, y: 420, id: 1});
      await checkPaintedTargets();
      const beforeLongPan = await page.locator("#stars").evaluate(el => el.style.transform);
      await touch("touchMove", [{x: 305, y: 420, id: 1}]);
      await page.waitForFunction(value => document.getElementById("stars").style.transform !== value, beforeLongPan);
      await checkPaintedTargets();
      await touch("touchEnd", []);
      await page.emulateMedia({forcedColors: "active"});
      const nativeStar = page.locator(".map-star:not(.self):not([hidden]) .star-core").first();
      await nativeStar.waitFor({state: "visible"});
      await page.emulateMedia({forcedColors: "none"});
      await nativeStar.waitFor({state: "hidden"});
      await checkPaintedTargets();
    }
    assert.deepEqual(errors, []);
  } finally { await ctx.close(); }
}

async function main() {
  const browser = await launch();
  try {
    let storageState, loginToStar, loginNavigation;
    if (process.env.PERF_LOGIN_EMAIL) {
      const auth = await context(browser);
      await auth.addInitScript(observeMap);
      const page = await auth.newPage();
      await configure(page);
      const start = await login(page, process.env.PERF_LOGIN_EMAIL);
      loginToStar = (await waitReady(page)).timestamp - start;
      loginNavigation = await page.evaluate(() => mapBench.navigation);
      storageState = await auth.storageState();
      await auth.close();
    }
    if (process.env.PERF_LOGIN_ONLY) {
      assert.ok(loginToStar, "Provide the fixture address via PERF_LOGIN_EMAIL");
      console.log(JSON.stringify({version: browser.version(), loginToStar, loginNavigation}));
      return;
    }
    if (process.env.PERF_CHECK_ONLY) {
      await checkMap(browser, storageState);
      console.log("Map browser checks passed");
      return;
    }
    const rounds = Number(process.env.PERF_REPEATS || 5);
    const rows = [];
    for (let i = 0; i < rounds; i++) {
      const ctx = await context(browser, storageState);
      await ctx.addInitScript(observeMap);
      const page = await ctx.newPage();
      page.on("pageerror", e => console.error("Page error", e.message));
      const cdp = await configure(page);
      let requests, clockOffset;
      cdp.on("Network.requestWillBeSent", e => {
        clockOffset = (e.wallTime - e.timestamp) * 1000;
        if (e.request.url.startsWith(origin + "/")) requests.set(e.requestId,
          {start: e.wallTime * 1000, chunks: []});
      });
      cdp.on("Network.dataReceived", e => requests.get(e.requestId)?.chunks.push({
        time: e.timestamp * 1000 + clockOffset, bytes: e.encodedDataLength,
      }));
      cdp.on("Network.loadingFinished", e => {
        const request = requests.get(e.requestId);
        if (request) request.end = e.timestamp * 1000 + clockOffset;
      });
      for (const cache of ["cold", "warm"]) {
        requests = new Map();
        await page.goto(origin + "/", {waitUntil: "commit"});
        const {timestamp, ...startup} = await waitReady(page);
        const started = [...requests.values()].filter(r => r.start <= timestamp);
        startup.startedRequests = started.length;
        const partial = started.filter(r => !r.end || r.end > timestamp);
        startup.partialBodyBytes = partial.flatMap(r => r.chunks)
          .filter(c => c.time <= timestamp).reduce((sum, c) => sum + c.bytes, 0);
        const movement = await motion(page, cdp);
        rows.push({cache, ...startup, ...movement});
      }
      if (process.env.PERF_TOUR) {
        // A wide overview exposes every region. Wait for keyset pages before moving again.
        await page.locator("#overview").tap();
        await page.waitForFunction(() => {
          const sky = JSON.parse(document.querySelector("#galaxy-map").textContent);
          const total = sky.galaxies.flatMap(g => g.clusters).reduce((n, c) => n + c.count, 0);
          return document.querySelectorAll(".map-star").length === total;
        }, null, {timeout: 60000});
        await page.waitForTimeout(500);
        const beforeIdle = await page.evaluate(() => mapBench.redraws);
        await page.waitForTimeout(500);
        const idleRedraws = (await page.evaluate(() => mapBench.redraws)) - beforeIdle;
        rows.push({cache: "overview", idleRedraws, ...await motion(page, cdp)});
      }
      await ctx.close();
    }
    const results = {};
    for (const cache of new Set(rows.map(r => r.cache))) {
      const values = rows.filter(r => r.cache === cache);
      results[cache] = Object.fromEntries(Object.keys(values[0]).filter(k => k !== "cache")
        .map(k => [k, Number(median(values.map(row => row[k])).toFixed(1))]));
    }
    console.log(JSON.stringify({version: browser.version(), loginToStar, rounds, results, rows}, null, 2));
    if (process.env.PERF_CHECK_MAP) await checkMap(browser, storageState);
  } finally { await browser.close(); }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
