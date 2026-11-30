/* Cursors belong to regions and projects. A camera move can interrupt a request
   without advancing the cursor or discarding stars already on screen. */
function createSkyLoader(stage, sky, receive, projectChanged) {
  const regions = new Map(), teams = new Map();
  const ownGalaxy = sky.people.find(person => person.self)?.region.split(":")[0];
  const retry = document.getElementById("retry-sky");
  for (const galaxy of sky.galaxies) for (const cluster of galaxy.clusters) {
    const first = cluster.id === sky.nearest;
    regions.set(cluster.id, {id: cluster.id, galaxy: galaxy.id, kind: "region",
      after: first ? sky.after : 0, done: first && sky.after === null});
  }
  let area = sky.nearest, galaxy = ownGalaxy, project = null, active, timer, started = false;
  function next() {
    const candidates = [...regions.values()].sort((a, b) => score(b) - score(a));
    if (project) candidates.unshift(teams.get(project));
    return candidates.find(job => !job.done && !job.failed);
  }
  function score(job) {
    return Number(job.id === area) * 8 + Number(job.galaxy === galaxy) * 4 +
      Number(job.id === sky.nearest) * 2 + Number(job.galaxy === ownGalaxy);
  }
  function wake() {
    if (!started) return;
    if (active && next() !== active.job) active.request.abort();
    if (!active) {
      clearTimeout(timer);
      timer = setTimeout(pump, 20);
    }
  }
  async function pump() {
    const job = next();
    if (!job || active) return;
    const request = new AbortController();
    active = {job, request};
    try {
      const url = new URL(stage.dataset.stars, location.href);
      url.searchParams.set(job.kind, job.id);
      if (job.after) url.searchParams.set("after", job.after);
      const response = await fetch(url, {signal: request.signal});
      if (!response.ok || response.redirected) throw Error();
      const data = await response.json();
      if (request.signal.aborted) return;
      if (job.kind === "project") for (const person of data.people) job.ids.add(person.id);
      receive(data.people);
      job.after = data.after;
      job.done = data.after === null;
      if (job.kind === "project" && project === job.id) projectChanged(job.ids);
    } catch (error) {
      if (!request.signal.aborted) {
        job.failed = true;
        retry.hidden = false;
      }
    } finally {
      active = null;
      wake();
    }
  }
  retry.onclick = () => {
    for (const job of [...regions.values(), ...teams.values()]) job.failed = false;
    retry.hidden = true;
    wake();
  };
  return {
    start() { started = true; wake(); },
    focus(g, cluster) { galaxy = g; area = cluster; wake(); },
    project(id) {
      project = id;
      if (id && !teams.has(id)) teams.set(id, {id, kind: "project", after: 0, ids: new Set()});
      projectChanged(teams.get(id)?.ids || new Set());
      wake();
    }
  };
}
