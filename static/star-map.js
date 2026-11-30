(() => {
  const stage = document.getElementById("star-stage");
  const layer = document.getElementById("stars");
  const canvas = document.getElementById("connections");
  const pen = canvas.getContext("2d");
  const sky = JSON.parse(document.getElementById("galaxy-map").textContent);
  const regions = new Map(), stars = new Map(), matches = new Set();
  const galaxies = new Map(sky.galaxies.map(g => [g.id, g]));
  const jump = document.getElementById("galaxy-jump");
  const picker = document.getElementById("project-jump");
  const opportunities = document.getElementById("map-openings");
  const notice = document.getElementById("region-status");
  const card = createStarCard(stage, chooseProject);
  const camera = {x: 0, y: 0, k: 1};
  const bounds = {w: Math.max(...sky.galaxies.map(g => g.x + g.w)), h: Math.max(...sky.galaxies.map(g => g.y + g.h))};
  const palette = [166, 242, 306, 202, 48, 270, 20, 188];
  let w, h, fit, self, frame, selectedProject = "", team = new Set(), filtered = false;
  let index, indexRequest, recruiting = new Set(), gestureEnded = 0;
  let mode = "overview";
  const locationProject = new URL(location.href).searchParams.get("project");

  function button(className, text) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = className;
    el.textContent = text;
    return el;
  }
  function position(el, x, y, visible) {
    if (el.hidden === visible) el.hidden = !visible;
    if (visible) el.style.transform = "translate(" + x.toFixed(1) + "px," + y.toFixed(1) + "px) translate(-50%,-50%)";
  }
  function screen(x, y) {
    return [(x - camera.x) * camera.k + w / 2, (y - camera.y) * camera.k + h / 2];
  }
  function within(x, y, margin = 30) {
    return x > -margin && x < w + margin && y > -margin && y < h + margin;
  }
  function invalidate() {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw(); });
  }
  function border(seed) {
    const path = new Path2D();
    for (let i = 0; i < 80; i++) {
      const t = i / 80 * Math.PI * 2;
      const r = 1 + .035 * Math.sin(t * 5 + seed) + .022 * Math.cos(t * 9 + seed);
      const x = r * Math.cos(t), y = r * Math.sin(t);
      if (i) path.lineTo(x, y); else path.moveTo(x, y);
    }
    path.closePath();
    return path;
  }
  function nebula(hue, seed) {
    // Rasterise the ambient light once. Camera movement only scales the sprite.
    const image = document.createElement("canvas");
    image.width = image.height = 192;
    const brush = image.getContext("2d");
    for (const [x, y, radius] of [[96, 95, 95], [67, 87, 60], [117, 111, 54]]) {
      const glow = brush.createRadialGradient(x, y, 0, x, y, radius);
      glow.addColorStop(0, "hsla(" + (hue + seed * 3) + ",63%,59%,.16)");
      glow.addColorStop(1, "hsla(" + hue + ",55%,42%,0)");
      brush.fillStyle = glow;
      brush.fillRect(0, 0, 192, 192);
    }
    return image;
  }
  for (const [i, g] of sky.galaxies.entries()) {
    g.hue = palette[i % palette.length];
    g.light = nebula(g.hue, i);
    g.el = button("galaxy-label", g.label);
    g.el.onclick = () => focusGalaxy(g);
    layer.append(g.el);
    g.clusters.forEach((c, j) => {
      c.galaxy = g;
      c.hue = (g.hue + j * 23) % 360;
      c.path = border(j + i * 2);
      c.el = button("cluster-label", c.label);
      c.el.title = c.full;
      c.el.setAttribute("aria-label", g.label + " · " + c.full);
      c.el.style.setProperty("--hue", c.hue);
      c.el.onclick = () => focusCluster(c);
      regions.set(c.id, c);
      layer.append(c.el);
    });
  }
  const projectNode = document.createElement("a");
  projectNode.className = "project-node";
  projectNode.hidden = true;
  layer.append(projectNode);

  // The same primary key always lands at the same point inside its territory,
  // including when a search or project page arrives before the region page.
  function receive(people) {
    for (const p of people) {
      const c = regions.get(p.region);
      if (!c || stars.has(p.id)) continue;
      const theta = p.id * 2.39996323;
      const r = c.r * .85 * Math.sqrt((p.id * .754877666) % 1);
      const el = button("map-star " + (p.self ? "self" : p.region === sky.nearest ? "peer" : "other"), "");
      el.dataset.person = p.id;
      el.setAttribute("aria-label", [p.self ? "Вы · " + p.name : p.name, c.full].join(" · "));
      el.setAttribute("aria-controls", "star-card");
      el.setAttribute("aria-haspopup", "dialog");
      el.setAttribute("aria-expanded", "false");
      el.style.setProperty("--territory-hue", c.hue);
      const core = document.createElement("i"), label = document.createElement("span");
      core.className = "star-core"; label.className = "star-name";
      label.textContent = p.self ? "Вы" : p.name;
      el.append(core, label);
      const item = {person: p, c, x: c.x + r * Math.cos(theta), y: c.y + r * Math.sin(theta), el};
      stars.set(p.id, item);
      if (p.self) self = item;
      el.onclick = event => { if (!event.detail || performance.now() > gestureEnded + 220) card.open(item, true); };
      el.onpointerenter = event => { if (event.pointerType === "mouse" && !event.buttons) card.open(item, false); };
      el.onpointerleave = card.leave;
      el.hidden = true;
      layer.append(el);
    }
    invalidate();
  }
  const loader = createSkyLoader(stage, sky, receive, ids => { team = ids; invalidate(); });
  function portrait(item) {
    if (item.photoRequested || !item.person.avatar) return;
    item.photoRequested = true;
    const img = new Image(32, 32);
    img.alt = ""; img.className = "star-portrait"; img.decoding = "async"; img.fetchPriority = "low";
    img.onload = () => { img.classList.add("ready"); item.el.append(img); };
    img.src = item.person.avatar;
  }
  function draw() {
    pen.clearRect(0, 0, w, h);
    const detail = camera.k >= .55;
    const portraits = camera.k >= 2;
    stage.classList.toggle("dense-overview", !detail);
    stage.classList.toggle("show-portraits", portraits);
    stage.classList.toggle("overlay-active", filtered || Boolean(selectedProject) || opportunities.checked);
    for (const g of galaxies.values()) {
      const [x, y] = screen(g.x, g.y), width = g.w * camera.k, height = g.h * camera.k;
      if (x + width >= 0 && y + height >= 0 && x <= w && y <= h) pen.drawImage(g.light, x, y, width, height);
      const gx = x + width / 2, gy = y + Math.min(height / 2, Math.max(12, 32 * camera.k));
      position(g.el, gx, gy, within(gx, gy, 60));
      for (const c of g.clusters) {
        const [cx, cy] = screen(c.x, c.y), radius = c.r * camera.k;
        if (within(cx, cy, radius * 1.1)) {
          pen.save(); pen.translate(cx, cy); pen.scale(radius, radius);
          pen.fillStyle = "hsla(" + c.hue + ",55%,50%,.12)";
          pen.strokeStyle = "hsla(" + c.hue + ",60%,68%,.49)";
          pen.lineWidth = 1 / radius; pen.fill(c.path); pen.stroke(c.path); pen.restore();
        }
        const labelY = cy - radius * .9;
        position(c.el, cx, labelY, (detail || mode === "galaxy" || mode === "cluster") && within(cx, labelY, 20));
      }
    }
    let sumX = 0, sumY = 0, n = 0;
    for (const [id, item] of stars) {
      [item.sx, item.sy] = screen(item.x, item.y);
      const visible = within(item.sx, item.sy);
      position(item.el, item.sx, item.sy, visible);
      if (team.has(id)) { sumX += item.x; sumY += item.y; n++; }
      if (!visible) continue;
      if (detail && !selectedProject && item.c.count > 1) {
        const [cx, cy] = screen(item.c.x, item.c.y);
        pen.strokeStyle = "rgba(162,195,225,.12)";
        pen.beginPath(); pen.moveTo(cx, cy); pen.lineTo(item.sx, item.sy); pen.stroke();
      }
      item.el.classList.toggle("highlight", team.has(id) || matches.has(id) ||
        (opportunities.checked && (item.person.available || recruiting.has(id))));
      if (portraits && within(item.sx, item.sy, 0)) portrait(item);
    }
    if (n && selectedProject) {
      const [x, y] = screen(sumX / n, sumY / n - 70);
      pen.beginPath();
      for (const id of team) {
        const member = stars.get(id);
        if (member) { pen.moveTo(x, y); pen.lineTo(member.sx, member.sy); }
      }
      pen.strokeStyle = "rgba(255,215,145,.7)"; pen.stroke();
      position(projectNode, x, y, within(x, y, 80));
    } else projectNode.hidden = true;
    document.getElementById("scale").textContent = Math.round(camera.k * 100) + "%";
    card.place();
  }
  function aim(x, y, k) {
    Object.assign(camera, {x, y, k: Math.max(fit, Math.min(4, k))});
    card.close();
    invalidate();
  }
  function overview() {
    mode = "overview"; jump.value = ""; notice.textContent = "";
    aim(bounds.w / 2, bounds.h / 2, fit);
    loader.focus(null, null);
  }
  function focusGalaxy(g) {
    mode = "galaxy"; jump.value = "";
    notice.textContent = g.clusters.length ? "" : "В этой галактике пока нет участников.";
    aim(g.x + g.w / 2, g.y + g.h / 2, Math.min((w - 30) / g.w, (h - 160) / g.h));
    loader.focus(g.id, null);
  }
  function focusCluster(c) {
    mode = "cluster"; jump.value = ""; notice.textContent = "";
    aim(c.x, c.y, Math.min((w - 20) / (2 * c.r), (h - 145) / (2 * c.r)));
    loader.focus(c.galaxy.id, c.id);
  }
  function home() {
    if (!self) return overview();
    mode = "self"; jump.value = ""; notice.textContent = "";
    aim(self.x, self.y, Math.max(.85, Math.min(1.35, w / (self.c.r * 1.55))));
    loader.focus(self.c.galaxy.id, self.c.id);
  }
  function resize() {
    w = stage.clientWidth; h = stage.clientHeight;
    fit = Math.max(.001, Math.min(1, (w - 32) / bounds.w, Math.max(40, h - 158) / bounds.h));
    const d = Math.min(devicePixelRatio || 1, 2);
    canvas.width = w * d; canvas.height = h * d; pen.setTransform(d, 0, 0, d, 0, 0);
    if (mode === "overview") Object.assign(camera, {x: bounds.w / 2, y: bounds.h / 2, k: fit});
    invalidate();
  }
  function zoomTo(k, x, y, targetX = x, targetY = y) {
    const next = Math.max(fit, Math.min(4, k));
    camera.x += (x - w / 2) / camera.k - (targetX - w / 2) / next;
    camera.y += (y - h / 2) / camera.k - (targetY - h / 2) / next;
    camera.k = next; mode = "manual"; notice.textContent = ""; invalidate();
  }
  function prioritizeView() {
    const g = sky.galaxies.find(g => camera.x >= g.x && camera.y >= g.y && camera.x <= g.x + g.w && camera.y <= g.y + g.h);
    if (!g) return;
    const c = g.clusters.find(c => Math.hypot(camera.x - c.x, camera.y - c.y) <= c.r);
    loader.focus(g.id, c?.id);
  }
  const pointers = new Map();
  let dragged = false, previous;
  function gesture() {
    const [a, b] = pointers.values();
    return b ? {x:(a.x+b.x)/2, y:(a.y+b.y)/2, span: Math.hypot(a.x-b.x,a.y-b.y)} : {...a, span:0};
  }
  function point(e) {
    const box = stage.getBoundingClientRect();
    return {x:e.clientX-box.left, y:e.clientY-box.top};
  }
  stage.addEventListener("pointerdown", e => {
    if (e.button !== 0) return;
    pointers.set(e.pointerId, point(e)); previous = gesture();
    if (pointers.size === 1) dragged = false;
  });
  stage.addEventListener("pointermove", e => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, point(e));
    const now = gesture();
    if (!dragged && pointers.size === 1 && Math.hypot(now.x-previous.x, now.y-previous.y) < 4) return;
    if (!dragged) card.close();
    dragged = true; stage.setPointerCapture(e.pointerId);
    zoomTo(camera.k * (previous.span && now.span ? now.span / previous.span : 1), previous.x, previous.y, now.x, now.y);
    previous = now;
  });
  function release(e) {
    if (!pointers.delete(e.pointerId)) return;
    if (pointers.size) previous = gesture();
    if (dragged) { gestureEnded = performance.now(); prioritizeView(); }
  }
  window.addEventListener("pointerup", release);
  window.addEventListener("pointercancel", release);
  stage.addEventListener("wheel", e => {
    e.preventDefault(); const p = point(e); zoomTo(camera.k * (e.deltaY < 0 ? 1.16 : 1/1.16), p.x, p.y); prioritizeView();
  }, {passive:false});
  document.getElementById("zoom-in").onclick = () => { zoomTo(camera.k*1.35,w/2,h/2); prioritizeView(); };
  document.getElementById("zoom-out").onclick = () => { zoomTo(camera.k/1.35,w/2,h/2); prioritizeView(); };
  document.getElementById("overview").onclick = overview;
  document.getElementById("center")?.addEventListener("click", home);
  jump.onchange = () => jump.value ? focusGalaxy(galaxies.get(jump.value)) : overview();

  function renderOptions() {
    picker.replaceChildren(new Option("Выберите проект", ""));
    for (const p of index || []) if (!opportunities.checked || p.recruiting) picker.add(new Option(p.title, String(p.id)));
    if (index && picker.options.length === 1) picker.options[0].text = opportunities.checked ? "Нет проектов с открытым набором" : "Проектов пока нет";
    picker.value = selectedProject;
  }
  async function loadIndex() {
    if (index) return index;
    if (!indexRequest) indexRequest = fetch(stage.dataset.projects).then(async response => {
      if (!response.ok || response.redirected) throw Error();
      index = (await response.json()).projects;
      recruiting = new Set(index.filter(p => p.recruiting).map(p => p.owner_id));
      renderOptions(); invalidate(); return index;
    }).catch(() => { document.getElementById("retry-index").hidden = false; return null; })
      .finally(() => { indexRequest = null; });
    return indexRequest;
  }
  let choiceVersion = 0;
  async function chooseProject(id) {
    const version = ++choiceVersion;
    if (id) {
      const list = await loadIndex();
      if (!list || choiceVersion !== version) return;
      const project = list.find(p => String(p.id) === id);
      if (!project) { notice.textContent = "Проект недоступен."; return; }
      projectNode.textContent = project.title;
      projectNode.href = stage.dataset.projectLink.replace(/0\/$/, id + "/");
      overview();
    }
    selectedProject = id;
    picker.value = id;
    loader.project(id);
    const url = new URL(location.href);
    if (id) url.searchParams.set("project", id); else url.searchParams.delete("project");
    history.replaceState(null, "", url);
    document.getElementById("map-layers").open = false;
    invalidate();
  }
  picker.onchange = () => chooseProject(picker.value);
  document.getElementById("map-layers").ontoggle = event => { if (event.target.open) loadIndex(); };
  document.getElementById("retry-index").onclick = event => { event.target.hidden = true; loadIndex(); };
  opportunities.onchange = async () => {
    document.getElementById("opportunity-hint").hidden = !opportunities.checked;
    await loadIndex();
    if (opportunities.checked && selectedProject && !index?.find(p => String(p.id) === selectedProject)?.recruiting) chooseProject("");
    renderOptions(); invalidate();
  };
  document.addEventListener("map:matches", event => {
    const data = event.detail;
    if (data.first) matches.clear();
    filtered = data.filtered;
    for (const p of data.people) matches.add(p.id);
    receive(data.people);
  });
  receive(sky.people); resize();
  if (self && sky.nearest) home();
  if (locationProject) chooseProject(locationProject);
  new ResizeObserver(resize).observe(stage);
  requestAnimationFrame(() => requestAnimationFrame(() => loader.start()));
})();
