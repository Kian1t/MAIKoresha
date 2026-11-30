/* Two visible regions can make progress together. Cursors advance only after
   successful pages, and the least-served visible region gets the next turn. */
function createSkyLoader(stage, sky, receive, projectChanged) {
  const regions = new Map(), teams = new Map(), active = new Map();
  const ownGalaxy = sky.people.find(person => person.self)?.region.split(":")[0];
  const retry = document.getElementById("retry-sky");
  for (const galaxy of sky.galaxies) for (const cluster of galaxy.clusters) {
    const first = cluster.id === sky.nearest;
    regions.set(cluster.id, {id: cluster.id, galaxy: galaxy.id, kind: "region", served: 0,
      after: first ? sky.after : 0, done: first && sky.after === null});
  }
  let area = sky.nearest, galaxy = ownGalaxy, project = null, started = false, turn = 0;
  let visible = new Set();
  function score(job) {
    if (job.kind === "project") return 5;
    if (visible.has(job.id)) return 4;
    if (job.id === area) return 3;
    if (job.galaxy === galaxy) return 2;
    return Number(job.galaxy === ownGalaxy);
  }
  function candidates() {
    const jobs = [...regions.values()];
    if (project) jobs.push(teams.get(project));
    return jobs.filter(job => !job.done && !job.failed)
      .sort((a, b) => score(b) - score(a) || a.served - b.served);
  }
  function wake() {
    if (!started) return;
    const jobs = candidates();
    for (const [job, request] of active) {
      if ((job.kind === "project" && job.id !== project) ||
          jobs.some(next => !active.has(next) && score(next) > score(job))) request.abort();
    }
    for (const job of jobs) {
      if (active.size >= 2) break;
      if (!active.has(job)) pump(job);
    }
  }
  async function pump(job) {
    const request = new AbortController();
    active.set(job, request);
    job.served = ++turn;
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
      active.delete(job);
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
    viewport(ids) {
      if (ids.length === visible.size && ids.every(id => visible.has(id))) return;
      visible = new Set(ids);
      wake();
    },
    project(id) {
      project = id;
      if (id && !teams.has(id)) teams.set(id, {id, kind: "project", after: 0, served: 0, ids: new Set()});
      projectChanged(teams.get(id)?.ids || new Set());
      wake();
    }
  };
}
