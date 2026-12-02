/* Two visible regions can make progress together. Cursors advance only after
   successful pages, and the least-served visible region gets the next turn. */
function createSkyLoader(stage, sky, receive, projectChanged) {
  const regions = new Map(), teams = new Map(), active = new Map();
  const retry = document.getElementById("retry-sky");
  for (const galaxy of sky.galaxies) for (const cluster of galaxy.clusters) {
    const first = cluster.id === sky.nearest;
    regions.set(cluster.id, {id: cluster.id, kind: "region", served: 0,
      after: first ? sky.after : 0, done: first && sky.after === null});
  }
  let area = sky.nearest, nearest = area, project = null, started = false, turn = 0;
  let visible = new Set();
  function score(job) {
    if (job.kind === "project") return 3;
    return visible.has(job.id) ? 2 : Number(job.id === area);
  }
  function candidates() {
    const jobs = [...visible].map(id => regions.get(id));
    if (regions.has(area) && !visible.has(area)) jobs.push(regions.get(area));
    if (project) jobs.push(teams.get(project));
    return jobs.filter(job => !job.done && !job.failed)
      .sort((a, b) => score(b) - score(a) || a.served - b.served ||
        Number(b.id === nearest) - Number(a.id === nearest));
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
    pause() {
      started = false;
      for (const request of active.values()) request.abort();
    },
    focus(cluster) { area = cluster; wake(); },
    viewport(ids, closest) {
      if (closest === nearest && ids.length === visible.size && ids.every(id => visible.has(id))) return;
      nearest = closest;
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
