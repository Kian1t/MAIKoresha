const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test } = require("node:test");
const { setImmediate: nextTurn } = require("node:timers/promises");
const vm = require("node:vm");

test("region pages follow the viewport and retry from the last successful cursor", async () => {
  const pending = [], received = [];
  const retry = {hidden: true};
  const scope = vm.createContext({URL, AbortController, location: {href: "http://localhost/"},
    document: {getElementById: () => retry},
    fetch: (url, {signal}) => new Promise(resolve => {
      pending.push({query: url.searchParams, signal, reply: (people, after, ok = true) => {
        resolve({ok, json: async () => ({people, after})});
      }});
    }),
  });
  vm.runInContext(readFileSync(join(__dirname, "../static/galaxy-loader.js"), "utf8"), scope);
  const loader = scope.createSkyLoader({dataset: {stars: "/map/stars/"}}, {
    galaxies: [{id: "1", clusters: [{id: "a"}, {id: "b"}, {id: "c"}]}], nearest: "a", after: 18,
  }, people => received.push(...people), () => {});
  loader.viewport(["a"], "a");
  loader.start();
  assert.deepEqual(pending.map(r => [r.query.get("region"), r.query.get("after")]), [["a", "18"]]);
  loader.focus(null);
  loader.viewport(["b"], "b");
  assert.equal(pending[0].signal.aborted, true);
  pending[0].reply(["stale"], null);
  pending[1].reply([], null, false);
  await nextTurn();
  assert.equal(retry.hidden, false);
  assert.deepEqual(received, []);
  retry.onclick();
  assert.equal(pending[2].query.get("region"), "b");
  pending[2].reply(["B1"], 23);
  await nextTurn();
  assert.equal(pending[3].query.get("after"), "23");
  pending[3].reply(["B2"], null);
  await nextTurn();
  loader.focus("removed-cohort");
  loader.viewport(["a"], "a");
  assert.equal(pending[4].query.get("after"), "18");
  pending[4].reply(["A2"], null);
  await nextTurn();
  loader.viewport(["b"], "b");
  assert.equal(pending.length, 5);
  assert.deepEqual(received, ["B1", "B2", "A2"]);
});
