const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const source = readFileSync(join(__dirname, "../static/avatar-fallback.js"), "utf8");

function fixture(status, replies) {
  const calls = [];
  const image = {isConnected: true, src: "http://localhost/avatars/1/version.webp"};
  const sandbox = {URL, location: {origin: "http://localhost"}, image,
    document: {addEventListener() {}, querySelectorAll: () => []},
    performance: {getEntriesByName: () => [{responseStatus: status}]},
    setTimeout: resolve => resolve(),
    fetch: async (url, options) => {
      calls.push([url, options.method]);
      const code = replies.shift();
      return {ok: code === 200, status: code, headers: new Map(
        code === 503 ? [["Retry-After", "1"]] : [["Content-Type", "image/webp"]])};
    }};
  const run = () => vm.runInNewContext(source + "\nretryPendingPhoto(image)", sandbox);
  return {run, calls, image};
}

test("pending image is requested by its original URL as soon as the server marks it ready", async () => {
  const {run, calls, image} = fixture(503, [503, 200]);
  const url = image.src;
  let reloads = 0;
  Object.defineProperty(image, "src", {get: () => url, set: value => { assert.equal(value, url); reloads++; }});
  assert.equal(await run(), true);
  assert.deepEqual(calls, [[url, "HEAD"], [url, "HEAD"]]);
  assert.equal(reloads, 1);
});

test("negative entries stop, including when the browser lacks resource responseStatus", async () => {
  const known = fixture(404, []);
  assert.equal(await known.run(), false);
  assert.equal(known.calls.length, 0);
  const unknown = fixture(undefined, [404]);
  assert.equal(await unknown.run(), false);
  assert.equal(unknown.calls.length, 1);
});

test("retries are bounded and removed images stop generating requests", async () => {
  const stalled = fixture(503, Array(6).fill(503));
  assert.equal(await stalled.run(), false);
  assert.equal(stalled.calls.length, 6);
  const removed = fixture(503, []);
  removed.image.isConnected = false;
  assert.equal(await removed.run(), true);
  assert.equal(removed.calls.length, 0);
});
