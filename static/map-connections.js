function createMapConnections(stage, stars, receive, invalidate, fitPath) {
  const panel = document.getElementById("connection-panel");
  const title = document.getElementById("connection-title");
  const status = document.getElementById("connection-status");
  const summary = document.getElementById("connection-summary");
  const list = document.getElementById("connection-steps");
  const distance = document.getElementById("circle-distance");
  const kind = document.getElementById("connection-type");
  const back = document.getElementById("return-circle");
  const fit = document.getElementById("fit-path");
  const retry = document.getElementById("retry-path");
  const edit = document.getElementById("connection-profile");
  const highlighted = new Set();
  let edges = [], path = [], request, origin, target;

  function message(text) {
    status.textContent = text;
    summary.textContent = text;
  }
  function link(label, url) {
    const a = document.createElement("a");
    a.href = url;
    a.textContent = label;
    return a;
  }
  function showPath(data) {
    path = data.people;
    receive(path);
    for (const p of path) highlighted.add(p.id);
    for (const [i, step] of data.steps.entries()) {
      edges.push({from: step.source, to: step.target, project: Boolean(step.projects.length)});
      const row = document.createElement("li"), reason = document.createElement("div");
      row.tabIndex = -1;
      row.append(link(i ? path[i].name : "Вы", path[i].url), " → ", link(path[i+1].name, path[i+1].url));
      if (step.projects.length) {
        reason.append(step.projects.length === 1 ? "Общий проект · " : "Общие проекты · ");
        step.projects.forEach((project, index) => {
          if (index) reason.append(", ");
          reason.append(link(project.title, project.url));
        });
        row.append(reason);
      }
      if (step.group) {
        const group = document.createElement("div");
        group.textContent = "Учебная группа в профилях · " + step.group;
        row.append(group);
      }
      list.append(row);
    }
    list.hidden = fit.hidden = !edges.length;
    message(edges.length ? "Итого: " + edges.length + (edges.length === 1 ? " рукопожатие" : " рукопожатия") :
      "Не нашли путь в пределах трёх рукопожатий с этим фильтром");
  }
  async function select(person) {
    request?.abort();
    target = person?.id === origin ? null : person;
    edges = [];
    path = [];
    highlighted.clear();
    if (origin) highlighted.add(origin);
    if (target) highlighted.add(target.id);
    title.textContent = target ? "Как мы связаны · " + target.name : "Мой круг";
    list.replaceChildren();
    list.hidden = fit.hidden = retry.hidden = true;
    back.hidden = !target;
    edit.hidden = Boolean(origin);
    distance.disabled = !origin;
    kind.disabled = !origin;
    panel.scrollTop = 0;
    invalidate();
    if (!origin) {
      message("Заполните профиль, чтобы увидеть свою звезду и связи.");
      return;
    }
    const url = new URL(stage.dataset.connections, location.href);
    url.searchParams.set("type", kind.value);
    url.searchParams.set("distance", distance.value);
    if (target) url.searchParams.set("target", target.id);
    const controller = new AbortController();
    request = controller;
    message(target ? "Ищем кратчайший путь…" : "Ищем участников круга…");
    try {
      const response = await fetch(url, {signal: controller.signal});
      if (!response.ok || response.redirected) throw Error();
      const data = await response.json();
      if (controller.signal.aborted) return;
      if (data.needs_profile) {
        origin = null;
        return select(null);
      }
      if (target) showPath(data);
      else {
        const projectPeers = new Set(data.project_neighbors);
        for (const id of data.members) {
          highlighted.add(id);
          if (distance.value === "1") edges.push({from: origin, to: id, project: projectPeers.has(id)});
        }
        const hops = distance.selectedOptions[0].textContent;
        message(data.members.length ? hops + " · Участников: " + data.members.length :
          hops + " · На этой дистанции связей нет.");
      }
    } catch {
      if (controller.signal.aborted) return;
      retry.hidden = false;
      message("Не удалось загрузить связи.");
    }
    invalidate();
  }
  distance.onchange = () => select(null);
  kind.onchange = retry.onclick = () => select(target);
  back.onclick = () => { select(null); title.focus({preventScroll: true}); };
  fit.onclick = () => fitPath(path.map(p => stars.get(p.id)), panel.offsetTop);

  function draw(pen, width, top) {
    pen.save();
    pen.lineWidth = 2;
    for (const edge of edges) {
      const a = stars.get(edge.from), b = stars.get(edge.to);
      if (!a || !b) continue;
      pen.setLineDash(edge.project ? [] : [5, 6]);
      pen.strokeStyle = edge.project ? "#ffe0a6" : "#acd7ef";
      pen.beginPath();
      pen.moveTo(a.sx, a.sy);
      pen.lineTo(b.sx, b.sy);
      pen.stroke();
    }
    pen.restore();
    if (path.length) {
      const fits = path.every(p => {
        const s = stars.get(p.id);
        return s && s.sx >= 20 && s.sx <= width-20 && s.sy >= top+20 && s.sy <= panel.offsetTop-20;
      });
      fit.style.visibility = fits ? "hidden" : "visible";
    }
  }
  function pickEdge(x, y) {
    let best, nearest = 8;
    for (const [i, edge] of edges.entries()) {
      const a = stars.get(edge.from), b = stars.get(edge.to);
      if (!a || !b) continue;
      const dx = b.sx-a.sx, dy = b.sy-a.sy, length = dx*dx+dy*dy;
      if (!length) continue;
      const t = Math.max(0, Math.min(1, ((x-a.sx)*dx + (y-a.sy)*dy) / length));
      const gap = Math.hypot(x-a.sx-t*dx, y-a.sy-t*dy);
      if (gap < nearest) { best = i; nearest = gap; }
    }
    if (best === undefined) return;
    if (!target) select(stars.get(edges[best].to).person);
    else {
      const row = list.children[best];
      row.focus({preventScroll: true});
      panel.scrollTop += row.getBoundingClientRect().top - panel.getBoundingClientRect().top - 12;
    }
  }
  new ResizeObserver(invalidate).observe(panel);
  return {highlighted, select, draw, pickEdge,
    toggle(active, own) {
      request?.abort();
      panel.hidden = !active;
      if (active) {
        origin = own?.person.id;
        select(null);
      }
    }
  };
}
