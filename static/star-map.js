function startStarMap(sky) {
  const stage = document.getElementById("star-stage");
  const layer = document.getElementById("stars");
  const canvas = document.getElementById("connections");
  const pen = canvas.getContext("2d");
  const regions = new Map(), stars = new Map(), matches = new Set();
  const galaxies = new Map(sky.galaxies.map(g => [g.id, g]));
  const jump = document.getElementById("galaxy-jump");
  if (jump.options.length === 1) {
    for (const galaxy of sky.galaxies) jump.add(new Option(galaxy.label, galaxy.id));
  }
  const modePicker = document.getElementById("map-mode");
  const modeBadge = document.getElementById("active-mode-label");
  const matchCount = document.getElementById("match-count");
  const notice = document.getElementById("region-status");
  const selfPointer = document.getElementById("self-pointer");
  const scaleLabel = document.getElementById("scale");
  const card = createStarCard(stage, chooseProject, () => {
    choiceVersion++;
    document.getElementById("connection-mode").value = "from";
    clubBrowse.setLens("connections");
    document.getElementById("connection-title").focus({preventScroll: true});
  });
  const camera = {x: 0, y: 0, k: 1};
  const bounds = {w: Math.max(1, ...sky.galaxies.map(g => g.x + g.w)), h: Math.max(1, ...sky.galaxies.map(g => g.y + g.h))};
  // The coordinate plane changes size on zoom. Each target spans 40 world
  // units, clamped in CSS so it stays usable at both ends of the zoom range.
  layer.style.setProperty("--star-hit-width", 40 / bounds.w * 100 + "%");
  layer.style.setProperty("--star-hit-height", 40 / bounds.h * 100 + "%");
  const palette = [166, 242, 306, 202, 48, 270, 20, 188];
  let w, h, fit, self, frame, layerX = 0, layerY = 0, selectedProject = "", team = new Set(), filtered = false;
  let index, gestureEnded = -Infinity, animation, layerScale, waitForMouseMove = false;
  let overlay = "overview", filterText = "", filterStatus = "", availability = "";
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const forcedColors = matchMedia("(forced-colors: active)");
  forcedColors.addEventListener("change", invalidate);
  const openings = new Map();
  const mast = document.querySelector(".mast");
  let headerHeight = mast.getBoundingClientRect().height;
  const network = createMapConnections(stage, stars, receive, invalidate, fitPath);

  function button(className, text) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = className;
    el.textContent = text;
    return el;
  }
  function transform(el, x, y) {
    el.style.transform = "translate(" + x.toFixed(1) + "px," + y.toFixed(1) + "px) translate(-50%,-50%)";
  }
  function position(el, x, y, visible) {
    if (el.hidden === visible) el.hidden = !visible;
    if (visible) transform(el, x - layerX, y - layerY);
  }
  function screen(x, y) {
    return [(x - camera.x) * camera.k + w / 2, (y - camera.y) * camera.k + h / 2];
  }
  function within(x, y, margin = 30) {
    return x > -margin && x < w + margin && y > -margin && y < h + margin;
  }
  function invalidate() {
    if (!document.body.classList.contains("cosmos")) return;
    if (!frame) frame = requestAnimationFrame(time => {
      frame = 0;
      if (animation) {
        const t = Math.min(1, (time - animation.start) / 380);
        const ease = 1 - Math.pow(1 - t, 3);
        for (const key of ["x", "y", "k"]) camera[key] = animation.from[key] + (animation.to[key] - animation.from[key]) * ease;
        if (t === 1) {
          Object.assign(camera, animation.to);
          animation = null;
        }
      }
      draw();
      if (animation) invalidate();
    });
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
    g.lightSeed = i;
    g.el = button("galaxy-label", g.label);
    g.el.style.setProperty("--hue", g.hue);
    g.el.onclick = () => focusGalaxy(g);
    layer.append(g.el);
    g.clusters.forEach((c, j) => {
      c.galaxy = g;
      c.hue = (g.hue + j * 6) % 360;
      c.lightSeed = j + i;
      c.el = button("cluster-label", c.label);
      c.el.title = c.full;
      c.el.setAttribute("aria-label", g.label + " · " + c.full);
      c.el.style.setProperty("--hue", c.hue);
      c.el.onclick = () => focusCluster(c);
      regions.set(c.id, c);
      layer.append(c.el);
    });
  }
  // Build once from the complete topology, never from a partially loaded page.
  const territories = [...regions.values()].map(c => {
    c.territory = {group: c.id, hub: {x: c.x, y: c.y}, radius: c.r + 26,
      stretch: c.stretch, tilt: c.tilt, hue: c.hue};
    return c.territory;
  });
  buildTerritories(territories);
  const territoryHit = document.createElement("canvas").getContext("2d");
  const projectNode = document.createElement("a");
  projectNode.className = "project-node";
  projectNode.hidden = true;
  layer.append(projectNode);

  // The same primary key always lands at the same point inside its territory,
  // including when a search or project page arrives before the region page.
  function starPosition(id, c) {
    const theta = id * 2.39996323;
    const density = .58 + .28 * ((id * .618033989) % 1);
    const r = c.r * Math.pow((id * .754877666) % 1, density);
    const x = r * Math.cos(theta) * (c.stretch || 1), y = r * Math.sin(theta);
    const tilt = c.tilt || 0;
    const dx = x * Math.cos(tilt) - y * Math.sin(tilt), dy = x * Math.sin(tilt) + y * Math.cos(tilt);
    // Overlapping outskirts are divided by a shared border. Keep each star on
    // its own side, using the same fixed geometry before and after pagination.
    for (let inset = 1; inset > .1; inset *= .96) {
      const point = {x: c.x + dx * inset, y: c.y + dy * inset};
      if (territoryHit.isPointInPath(c.territory.area, point.x, point.y)) return point;
    }
    return {x: c.x, y: c.y};
  }

  function starControls(el) {
    if (overlay === "connections") {
      el.setAttribute("aria-controls", "connection-panel");
      el.removeAttribute("aria-haspopup");
      el.removeAttribute("aria-expanded");
    } else {
      el.setAttribute("aria-controls", "star-card");
      el.setAttribute("aria-haspopup", "dialog");
      el.setAttribute("aria-expanded", "false");
    }
  }
  function receive(people) {
    const buttons = document.createDocumentFragment();
    for (const p of people) {
      const c = regions.get(p.region);
      if (!c) continue;
      if (stars.has(p.id)) {
        const item = stars.get(p.id);
        if (item.person.avatar !== p.avatar) {
          item.photoRequested = false;
          item.el.querySelector(".star-portrait")?.remove();
          item.el.classList.remove("has-portrait");
        }
        item.person = p;
        item.lastAvailability = undefined;
        continue;
      }
      const el = button("map-star " + (p.self ? "self" : p.region === sky.nearest ? "peer" : "other"), "");
      el.dataset.person = p.id;
      el.setAttribute("aria-label", [p.self ? "Вы · " + p.name : p.name, c.full].join(" · "));
      starControls(el);
      el.style.setProperty("--territory-hue", c.hue);
      el.style.setProperty("--star-size", (5 + (p.id * .618033989 % 1) * 4).toFixed(2) + "px");
      el.style.setProperty("--star-light", (.65 + (p.id * .414213562 % 1) * .35).toFixed(2));
      const core = document.createElement("i"), label = document.createElement("span");
      core.className = "star-core"; label.className = "star-name";
      label.textContent = p.self ? "Вы" : p.name;
      el.append(core, label);
      if (p.available) {
        const badge = document.createElement("span");
        badge.className = "seeking-badge";
        badge.innerHTML = '<b aria-hidden="true">＋</b><span>Ищу команду</span>';
        el.append(badge);
      }
      const item = {person: p, c, ...starPosition(p.id, c), el, lastAvailability: "", highlighted: false};
      el.style.left = item.x / bounds.w * 100 + "%";
      el.style.top = item.y / bounds.h * 100 + "%";
      stars.set(p.id, item);
      if (p.self) self = item;
      el.onclick = event => {
        if (event.detail && performance.now() <= gestureEnded + 220) return;
        if (overlay === "connections") network.select(item.person);
        else card.open(item, true);
        invalidate();
      };
      el.onpointerenter = event => {
        if (waitForMouseMove || animation || event.pointerType !== "mouse" || event.buttons) return;
        if (overlay !== "connections") card.preview(item);
        invalidate();
      };
      el.onpointerleave = () => {
        if (!waitForMouseMove) { card.leave(); invalidate(); }
      };
      el.onfocus = el.onblur = invalidate;
      el.hidden = true;
      buttons.append(el);
    }
    layer.append(buttons);
    invalidate();
  }
  const loader = createSkyLoader(stage, sky, receive, ids => { team = ids; invalidate(); });
  function portrait(item) {
    if (item.photoRequested || !item.person.avatar) return;
    item.photoRequested = true;
    const img = new Image(32, 32);
    img.alt = ""; img.className = "star-portrait"; img.decoding = "async"; img.fetchPriority = "low";
    const url = item.person.avatar;
    img.onerror = () => retryPendingPhoto(img, () => item.person.avatar === url);
    img.onload = () => {
      if (item.person.avatar !== url) return;
      img.classList.add("ready");
      item.el.append(img);
      item.el.classList.add("has-portrait");
    };
    img.src = item.person.avatar;
  }
  function groupLabel(c, cx, cy, radius, detail, labels, hudTop) {
    c.el.classList.toggle("cluster-detail", detail);
    if (radius <= 19 || !c.territory.visible) {
      if (!c.el.hidden) c.el.hidden = true;
      return;
    }
    const half = c.label.length * (detail ? 3.8 : 3.4) + 10;
    const left = half + 8, right = w - half - 8;
    const top = hudTop + 48, bottom = h - 85;
    const preferred = {x: Math.max(left, Math.min(right, cx)), y: Math.max(top, Math.min(bottom, cy - radius * .8))};
    const candidates = [preferred];
    // Keep a clipped territory identifiable, with the label inside its border.
    const reach = radius * 1.3;
    const x1 = Math.max(left, cx - reach), x2 = Math.min(right, cx + reach);
    const y1 = Math.max(top, cy - reach), y2 = Math.min(bottom, cy + reach);
    for (const fx of [.2, .5, .8]) for (const fy of [.2, .5, .8]) {
      candidates.push({x: x1 + (x2 - x1) * fx, y: y1 + (y2 - y1) * fy});
    }
    candidates.sort((a, b) => Math.hypot(a.x - preferred.x, a.y - preferred.y) - Math.hypot(b.x - preferred.x, b.y - preferred.y));
    const anchor = candidates.find(({x, y}) => x >= left && x <= right && y >= top && y <= bottom &&
      !labels.some(label => Math.abs(label.x - x) < label.width / 2 + half && Math.abs(label.y - y) < 27) &&
      [-half, 0, half].every(dx => territoryHit.isPointInPath(c.territory.area,
        (x + dx - w / 2) / camera.k + camera.x, (y - h / 2) / camera.k + camera.y)));
    if (anchor) labels.push({...anchor, width: half * 2});
    position(c.el, anchor?.x || 0, anchor?.y || 0, Boolean(anchor));
  }
  function drawSelfPointer(visible, hudTop) {
    if (!selfPointer || !self) return;
    if (visible) {
      if (document.activeElement === selfPointer) self.el.focus({preventScroll: true});
      if (!selfPointer.hidden) selfPointer.hidden = true;
      return;
    }

    // Intersect the direction to the star with the edges inside the controls.
    const side = Math.min(42, w / 2);
    const bottom = Math.max(22, h - 78);
    const top = Math.min(bottom, hudTop + 29);
    const centerX = w / 2, centerY = (top + bottom) / 2;
    const dx = self.sx - centerX, dy = self.sy - centerY;
    const scale = Math.min(
      dx ? (centerX - side) / Math.abs(dx) : Infinity,
      dy ? (bottom - centerY) / Math.abs(dy) : Infinity,
    );
    const x = centerX + dx * scale, y = centerY + dy * scale;
    selfPointer.style.setProperty("--direction", Math.atan2(self.sy - y, self.sx - x) + "rad");
    selfPointer.hidden = false;
    transform(selfPointer, x, y);
  }

  function placeNames(visible, labels, hudTop) {
    const occupied = labels.map(label => ({left: label.x - label.width / 2, right: label.x + label.width / 2,
      top: label.y - 14, bottom: label.y + 14}));
    for (const item of visible) {
      item.priority = Number(item === self) * 4 + Number(item.el.matches(":focus-visible,[aria-expanded=true]")) * 2 +
        Number(item.highlighted);
    }
    visible.sort((a, b) => b.priority - a.priority || a.person.id - b.person.id);
    for (const item of visible) {
      const focused = item.el.matches(":hover,:focus-visible,[aria-expanded=true]");
      const width = Math.min(190, item.person.name.length * 7 + 8);
      const left = item.labelLeft ? item.sx - width + 16 : item.sx - width / 2;
      const box = {left, right: left + width, top: item.sy + 20, bottom: item.sy + 40};
      const clear = box.left >= 8 && box.right <= w - 8 && box.top > hudTop && box.bottom < h - 68 &&
        !occupied.some(other => box.left < other.right + 6 && box.right > other.left - 6 &&
          box.top < other.bottom + 5 && box.bottom > other.top - 5);
      const show = item === self || focused || clear;
      item.el.classList.toggle("name-visible", show);
      if (show) occupied.push(box);
    }
  }

  // The visual and its native hit target share the same world coordinates.
  function starSprite(cluster) {
    if (cluster.sprite) return cluster.sprite;
    const sprite = document.createElement("canvas");
    sprite.width = sprite.height = 76;
    const brush = sprite.getContext("2d");
    brush.scale(2, 2);
    const color = "hsl(" + cluster.hue + ",65%,84%)";
    const glow = brush.createRadialGradient(19, 19, 0, 19, 19, 19);
    glow.addColorStop(0, color);
    glow.addColorStop(.28, "hsla(" + cluster.hue + ",65%,84%,.45)");
    glow.addColorStop(.7, "hsla(" + cluster.hue + ",65%,84%,.03)");
    glow.addColorStop(1, "transparent");
    brush.fillStyle = glow;
    brush.fillRect(0, 0, 38, 38);
    const ray = brush.createLinearGradient(9.5, 0, 28.5, 0);
    ray.addColorStop(0, "transparent"); ray.addColorStop(.5, color); ray.addColorStop(1, "transparent");
    brush.fillStyle = ray;
    brush.fillRect(9.5, 18.5, 19, 1);
    brush.translate(19, 19); brush.rotate(Math.PI / 2); brush.translate(-19, -19);
    brush.fillRect(9.5, 18.5, 19, 1);
    brush.fillStyle = "white";
    brush.beginPath(); brush.arc(19, 19, 2, 0, 2 * Math.PI); brush.fill();
    cluster.sprite = sprite;
    return sprite;
  }

  const field = document.createElement("canvas");
  const fieldPen = field.getContext("2d");
  let fieldX, fieldY, fieldScale, fieldCount;
  function paintStars(context, offsetX, offsetY, width, height, highlights) {
    const sizeFactor = Math.max(1, Math.min(1.8, camera.k * 2));
    for (const [id, item] of stars) {
      if (item === self) continue;
      const x = item.x * camera.k + offsetX, y = item.y * camera.k + offsetY;
      const size = (32 + 12 * (id * .618033989 % 1)) * sizeFactor;
      if (x + size/2 < 0 || x - size/2 > width || y + size/2 < 0 || y - size/2 > height) continue;
      const dim = highlights && !highlights.has(id) && !item.el.matches(":focus-visible,[aria-expanded=true]");
      context.globalAlpha = (.65 + (id * .414213562 % 1) * .35) * (dim ? .28 : 1);
      context.drawImage(starSprite(item.c), x - size/2, y - size/2, size, size);
    }
    context.globalAlpha = 1;
  }
  function drawStarField(scaleChanged, highlights) {
    if (scaleChanged || highlights) {
      paintStars(pen, layerX, layerY, w, h, highlights);
      return;
    }
    // Keep one padded viewport. Dragging usually moves this bitmap without
    // repainting any stars. Newly loaded participants invalidate it immediately.
    const pad = 160, width = w + pad * 2, height = h + pad * 2;
    if (fieldScale !== camera.k || fieldCount !== stars.size ||
        Math.abs(layerX - fieldX) > pad || Math.abs(layerY - fieldY) > pad) {
      if (!dragged || !pointers.size) {
        paintStars(pen, layerX, layerY, w, h);
        return;
      }
      const ratio = Math.min(canvas.width / w, Math.sqrt(4_000_000 / (width * height)));
      const pixelsW = Math.round(width * ratio), pixelsH = Math.round(height * ratio);
      if (field.width !== pixelsW || field.height !== pixelsH) {
        field.width = pixelsW; field.height = pixelsH;
      }
      fieldPen.setTransform(pixelsW / width, 0, 0, pixelsH / height, 0, 0);
      fieldPen.clearRect(0, 0, width, height);
      fieldX = layerX; fieldY = layerY; fieldScale = camera.k; fieldCount = stars.size;
      paintStars(fieldPen, fieldX + pad, fieldY + pad, width, height);
    }
    pen.drawImage(field, layerX - fieldX - pad, layerY - fieldY - pad, width, height);
  }

  function draw() {
    // Buttons keep percentage positions and constant screen-sized hit areas.
    // A zoom changes the coordinate plane once, even with every region loaded.
    layerX = w / 2 - camera.x * camera.k;
    layerY = h / 2 - camera.y * camera.k;
    layer.style.transform = "translate(" + layerX + "px," + layerY + "px)";
    const scaleChanged = layerScale !== camera.k;
    if (scaleChanged) {
      layerScale = camera.k;
      layer.style.width = bounds.w * layerScale + "px";
      layer.style.height = bounds.h * layerScale + "px";
    }
    pen.clearRect(0, 0, w, h);
    drawSkyBackground(pen, camera, w, h);
    const detail = camera.k >= Math.max(.55, fit * 1.4);
    const portraits = camera.k >= 2;
    const showNames = camera.k >= (w >= 1000 ? 1.2 : w >= 650 ? 1.5 : 2);
    const highlights = overlay === "connections" ? network.highlighted : filtered ? matches : null;
    stage.classList.toggle("canvas-stars", !forcedColors.matches);
    stage.classList.toggle("show-names", showNames);
    stage.classList.toggle("show-portraits", portraits);
    stage.classList.toggle("overlay-active", Boolean(highlights));
    const hudTop = headerHeight + (overlay === "overview" && !filtered ? 0 : 54);
    const labels = [];
    for (const g of galaxies.values()) {
      const [x, y] = screen(g.x, g.y), width = g.w * camera.k, height = g.h * camera.k;
      const glow = Math.min(width, height) * .32;
      if (x + width + glow >= 0 && y + height + glow >= 0 && x - glow <= w && y - glow <= h) {
        g.light ??= nebula(g.hue, g.lightSeed);
        pen.drawImage(g.light, x - glow, y - glow, width + 2 * glow, height + 2 * glow);
      }
      const onScreen = x + width > 30 && x < w - 30 && y + height > headerHeight + 20 && y < h - 60;
      const gx = Math.max(48, Math.min(w - 48, x + width / 2));
      let gy = Math.max(hudTop + 20, y + Math.max(12, 18 * camera.k));
      const labelWidth = g.label.length * 8 + 18;
      while (labels.some(label => Math.abs(label.x - gx) < (label.width + labelWidth) / 2 &&
          Math.abs(label.y - gy) < 27)) gy += 28;
      const showLabel = onScreen && gy < h - 65;
      if (showLabel) labels.push({x: gx, y: gy, width: labelWidth});
      position(g.el, gx, gy, showLabel);
      for (const c of g.clusters) {
        const [cx, cy] = screen(c.x, c.y), radius = c.r * camera.k;
        c.territory.visible = within(cx, cy, (c.r * Math.max(1, c.stretch || 1) + 60) * camera.k);
        const spread = radius * 1.6;
        if (within(cx, cy, spread)) {
          c.light ??= nebula(c.hue, c.lightSeed);
          pen.drawImage(c.light, cx - spread, cy - spread, spread * 2, spread * 2);
        }
        groupLabel(c, cx, cy, radius, detail, labels, hudTop);
      }
    }
    paintTerritories(pen, territories, w / 2 - camera.x * camera.k, h / 2 - camera.y * camera.k, camera.k);
    const showTeam = overlay === "projects" && selectedProject;
    const visibleStars = [];
    for (const [id, item] of stars) {
      [item.sx, item.sy] = screen(item.x, item.y);
      const visible = item === self
        ? within(item.sx, item.sy, 0) && item.sy >= headerHeight && item.sy < h - 64
        : within(item.sx, item.sy);
      if (item.el.hidden === visible) item.el.hidden = !visible;
      if (item === self) {
        drawSelfPointer(visible, hudTop);
        item.el.classList.toggle("label-right", item.sx < 20);
      }
      if (!visible) continue;
      const labelLeft = item.sx > w - (item === self ? 20 : 140);
      if (item.labelLeft !== labelLeft) {
        item.labelLeft = labelLeft;
        item.el.classList.toggle("label-left", labelLeft);
      }
      if (item.lastAvailability !== availability) {
        item.el.setAttribute("aria-label", [item.person.self ? "Вы · " + item.person.name : item.person.name,
          item.c.full, availability && item.person.available ? "Ищу команду" : ""].filter(Boolean).join(" · "));
        item.lastAvailability = availability;
      }
      if (showNames) visibleStars.push(item);
      const highlighted = Boolean(highlights?.has(id));
      if (item.highlighted !== highlighted) {
        item.highlighted = highlighted;
        item.el.classList.toggle("highlight", highlighted);
      }
      if (portraits && within(item.sx, item.sy, 0)) portrait(item);
    }
    if (showNames) placeNames(visibleStars, labels, hudTop);
    if (overlay === "connections") network.draw(pen, w, hudTop);
    const project = index?.find(p => String(p.id) === selectedProject);
    const cluster = project && regions.get(project.region);
    if (showTeam && cluster) {
      const anchor = starPosition(project.owner_id, cluster);
      const [x, y] = screen(anchor.x, anchor.y - 65);
      pen.beginPath();
      for (const id of team) {
        const member = stars.get(id);
        if (member && (!filtered || matches.has(id))) { pen.moveTo(x, y); pen.lineTo(member.sx, member.sy); }
      }
      pen.strokeStyle = "rgba(255,215,145,.7)"; pen.stroke();
      position(projectNode, x, y, within(x, y, 80));
    } else if (!projectNode.hidden) projectNode.hidden = true;
    if (!forcedColors.matches) drawStarField(scaleChanged, highlights);
    for (const item of openings.values()) {
      const [x, y] = screen(item.x, item.y);
      const relevant = overlay === "connections" ? network.highlighted.has(item.owner) : matches.has(item.owner);
      position(item.el, x, y + item.offset, ["recruiting", "either"].includes(availability) && relevant && within(x, y + item.offset, 70));
    }
    prioritizeView();
    const scaleText = Math.round(camera.k * 100) + "%";
    if (scaleLabel.textContent !== scaleText) scaleLabel.textContent = scaleText;
    card.place();
  }
  function aim(x, y, k, animate = true) {
    waitForMouseMove = true;
    const to = {x, y, k: Math.max(.025, Math.min(4, k))};
    animation = animate && !reduced.matches ? {from: {...camera}, to, start: performance.now()} : null;
    if (!animation) Object.assign(camera, to);
    card.close();
    invalidate();
  }
  function overview() {
    jump.value = ""; notice.textContent = "";
    aim(bounds.w / 2, bounds.h / 2, fit);
    loader.focus(null);
  }
  function fitPath(items, panelTop) {
    const x = items.map(s => s.x), y = items.map(s => s.y);
    const left = Math.min(...x), right = Math.max(...x), top = Math.min(...y), bottom = Math.max(...y);
    const usableTop = headerHeight + 54, usableBottom = panelTop;
    const k = Math.max(.025, Math.min(camera.k, (w-64) / Math.max(1, right-left),
      Math.max(1, usableBottom-usableTop-64) / Math.max(1, bottom-top)));
    aim((left+right)/2, (top+bottom)/2 + (h-usableTop-usableBottom)/(2*k), k);
  }
  function focusGalaxy(g) {
    jump.value = "";
    notice.textContent = g.clusters.length ? "" : "В этой галактике пока нет участников.";
    aim(g.x + g.w / 2, g.y + g.h / 2, Math.min((w - 30) / (g.w * 1.25), (h - 160) / g.h));
    loader.focus(null);
  }
  function focusCluster(c) {
    jump.value = ""; notice.textContent = "";
    aim(c.x, c.y, Math.min((w - 20) / (2 * c.r), (h - 145) / (2 * c.r)));
    loader.focus(c.id);
  }
  function home(animate = true) {
    if (!self) return overview();
    jump.value = ""; notice.textContent = "";
    aim(self.x, self.y, Math.max(.85, Math.min(1.35, w / (self.c.r * 1.55))), animate);
    loader.focus(self.c.id);
  }
  function resize() {
    if (!stage.clientWidth || !stage.clientHeight) return;
    headerHeight = mast.getBoundingClientRect().height;
    document.body.style.setProperty("--map-header-height", headerHeight + "px");
    w = stage.clientWidth; h = stage.clientHeight;
    fieldScale = undefined;
    fit = Math.max(.001, Math.min(1, (w - 32) / bounds.w, Math.max(40, h - 158) / bounds.h));
    const d = Math.min(devicePixelRatio || 1, 2);
    canvas.width = w * d; canvas.height = h * d; pen.setTransform(d, 0, 0, d, 0, 0);
    if (!camera.ready) Object.assign(camera, {x: bounds.w / 2, y: bounds.h / 2, k: fit});
    camera.ready = true;
    invalidate();
  }
  function zoomTo(k, x, y, targetX = x, targetY = y) {
    animation = null;
    waitForMouseMove = true;
    card.closePreview();
    const next = Math.max(.025, Math.min(4, k));
    camera.x += (x - w / 2) / camera.k - (targetX - w / 2) / next;
    camera.y += (y - h / 2) / camera.k - (targetY - h / 2) / next;
    camera.k = next; notice.textContent = ""; invalidate();
  }
  function prioritizeView() {
    const left = camera.x - w / (2 * camera.k), right = camera.x + w / (2 * camera.k);
    const top = camera.y - h / (2 * camera.k), bottom = camera.y + h / (2 * camera.k);
    const ids = [];
    let nearest, nearestDistance = Infinity;
    for (const c of regions.values()) {
      const reach = c.r * 1.3;
      if (c.x + reach < left || c.x - reach > right || c.y + reach < top || c.y - reach > bottom) continue;
      ids.push(c.id);
      const distance = (c.x - camera.x) ** 2 + (c.y - camera.y) ** 2;
      if (distance < nearestDistance) { nearest = c.id; nearestDistance = distance; }
    }
    loader.viewport(ids, nearest);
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
    animation = null;
    pointers.set(e.pointerId, point(e)); previous = gesture();
    if (pointers.size === 1) {
      dragged = false;
      gestureEnded = -Infinity; // A fresh press can activate a star immediately after release.
    }
  });
  stage.addEventListener("pointermove", e => {
    if (!pointers.has(e.pointerId)) {
      // Camera motion can move dozens of stars under a stationary mouse.
      if (waitForMouseMove && !animation && e.pointerType === "mouse" && !e.buttons) {
        waitForMouseMove = false;
        const star = e.target.closest(".map-star");
        if (star && overlay !== "connections") { card.preview(stars.get(Number(star.dataset.person))); invalidate(); }
      }
      return;
    }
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
    if (!dragged) return;
    gestureEnded = performance.now();
    invalidate();
  }
  window.addEventListener("pointerup", release);
  window.addEventListener("pointercancel", release);
  stage.addEventListener("click", e => {
    if (overlay !== "connections" || e.target.closest("button,a") || performance.now() <= gestureEnded + 220) return;
    const p = point(e);
    network.pickEdge(p.x, p.y);
  });
  stage.addEventListener("wheel", e => {
    e.preventDefault(); const p = point(e); zoomTo(camera.k * (e.deltaY < 0 ? 1.16 : 1/1.16), p.x, p.y);
  }, {passive:false});
  function cameraButton(id, action) {
    const button = document.getElementById(id);
    if (!button) return;
    let press, lastTouch = -Infinity;
    button.addEventListener("pointerdown", event => {
      if (event.pointerType === "touch") press = {id:event.pointerId, x:event.clientX, y:event.clientY};
    });
    button.addEventListener("pointercancel", () => { press = null; });
    button.addEventListener("pointerup", event => {
      if (press?.id !== event.pointerId) return;
      const tapped = Math.hypot(event.clientX - press.x, event.clientY - press.y) < 8;
      press = null;
      if (tapped) {
        lastTouch = performance.now();
        action();
      }
    });
    // Keep keyboard/mouse activation and ignore the duplicate compatibility click.
    button.addEventListener("click", event => {
      if (!event.detail || performance.now() - lastTouch > 700) action();
    });
  }
  cameraButton("zoom-in", () => zoomTo(camera.k*1.35,w/2,h/2));
  cameraButton("zoom-out", () => zoomTo(camera.k/1.35,w/2,h/2));
  cameraButton("overview", overview);
  const returnToSelf = () => home();
  cameraButton("self-pointer", returnToSelf);
  jump.onchange = () => {
    if (jump.value) focusGalaxy(galaxies.get(jump.value));
    else overview();
    document.dispatchEvent(new CustomEvent("map:close-search"));
  };

  function setOverlay(value, typing) {
    const changeControls = (overlay === "connections") !== (value === "connections");
    overlay = value;
    stage.dataset.mode = value;
    card.close();
    if (changeControls) for (const {el} of stars.values()) starControls(el);
    network.toggle(value === "connections", self, typing);
    loader.project(value === "projects" ? selectedProject : null);
    updateModeBadge();
    invalidate();
  }
  function syncBrowse(event) {
    choiceVersion++;
    const params = clubBrowse.params();
    selectedProject = params.get("project") || "";
    availability = params.get("availability") || "";
    stage.dataset.availability = availability;
    filtered = params.size > 0;
    setOverlay(params.get("lens") || "overview", event?.detail?.typing);
    updateProjectNode();
    if (overlay === "projects" || ["recruiting", "either"].includes(availability)) {
      clubBrowse.loadProjects().then(receiveProjects);
    }
  }
  let filtersChangedWhileHidden = false;
  document.addEventListener("browse:change", event => {
    if (document.body.classList.contains("cosmos")) syncBrowse(event);
    else filtersChangedWhileHidden = true;
  });
  document.addEventListener("people:view-changed", () => {
    if (!document.body.classList.contains("cosmos")) {
      loader.pause();
      cancelAnimationFrame(frame);
      frame = 0;
      animation = null;
      return;
    }
    if (filtersChangedWhileHidden) syncBrowse();
    filtersChangedWhileHidden = false;
    resize();
    loader.start();
  });
  function updateModeBadge() {
    const selected = modePicker.querySelector('[data-mode="' + overlay + '"]');
    let text = selected.textContent;
    if (overlay === "projects" && selectedProject) text += " · " + (index?.find(p => String(p.id) === selectedProject)?.title || "");
    if (filtered) text += " · " + [filterText, filterStatus].filter(Boolean).join(" · ");
    modeBadge.textContent = text;
    modeBadge.parentElement.hidden = overlay === "overview" && !filtered;
    document.getElementById("club-search").dataset.filtered = String(overlay !== "overview" || filtered);
  }
  document.getElementById("reset-map-mode").onclick = () => {
    choiceVersion++;
    clubBrowse.reset();
  };
  function renderOptions() {
    const offsets = new Map();
    for (const p of index || []) {
      const c = regions.get(p.region);
      if (!p.recruiting || !c || openings.has(p.id)) continue;
      const el = document.createElement("a");
      el.className = "opening-node";
      el.textContent = "◇ Набор · " + p.title;
      el.title = "Открыт набор в проект «" + p.title + "»";
      el.href = stage.dataset.projectLink.replace(/0\/$/, p.id + "/");
      const offset = offsets.get(p.owner_id) || 0;
      offsets.set(p.owner_id, offset + 26);
      openings.set(p.id, {...starPosition(p.owner_id, c), owner: p.owner_id, el, offset: -40 - offset});
      el.hidden = true;
      layer.append(el);
    }
  }
  function updateProjectNode() {
    const project = index?.find(p => String(p.id) === selectedProject);
    if (project) {
      projectNode.textContent = project.title;
      projectNode.href = stage.dataset.projectLink.replace(/0\/$/, project.id + "/");
    }
  }
  function receiveProjects(projects) {
    if (!projects || index === projects) return;
    index = projects;
    renderOptions();
    updateProjectNode();
    updateModeBadge();
    invalidate();
  }
  document.addEventListener("browse:projects", event => receiveProjects(event.detail));
  let choiceVersion = 0;
  async function chooseProject(id) {
    const version = ++choiceVersion;
    if (id) {
      const list = await clubBrowse.loadProjects();
      if (!list || choiceVersion !== version) return;
      const project = list.find(p => String(p.id) === id);
      if (!project) { notice.textContent = "Проект недоступен."; return; }
      projectNode.textContent = project.title;
      projectNode.href = stage.dataset.projectLink.replace(/0\/$/, id + "/");
    }
    clubBrowse.setLens(id ? "projects" : "overview", id);
  }
  function filterSummary(data, status) {
    filterText = data.label;
    filterStatus = status;
    matchCount.textContent = status;
    updateModeBadge();
  }
  document.addEventListener("map:filter-pending", event => {
    const data = event.detail;
    matches.clear(); filtered = data.filtered;
    filterSummary(data, data.filtered ? "Поиск…" : "");
    invalidate();
  });
  document.addEventListener("map:filter-error", () => { filterStatus = "Ошибка загрузки"; matchCount.textContent = "Загрузка прервалась. Повторите поиск."; updateModeBadge(); });
  document.addEventListener("map:matches", event => {
    const data = event.detail;
    if (data.first) matches.clear();
    filtered = data.filtered;
    filterSummary(data, data.filtered ? "Найдено: " + data.total : "");
    for (const p of data.people) matches.add(p.id);
    receive(data.people);
  });
  receive(sky.people); resize();
  syncBrowse();
  if (self && sky.nearest) home(false);
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(stage);
  resizeObserver.observe(mast);
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (document.body.classList.contains("cosmos")) loader.start();
  }));
}
const embeddedSky = document.getElementById("galaxy-map");
let mapStarted = Boolean(embeddedSky);
let skyRequest;
if (embeddedSky) startStarMap(JSON.parse(embeddedSky.textContent));

async function ensureStarMap() {
  if (mapStarted) return;
  if (!skyRequest) {
    skyRequest = fetch(document.getElementById("star-stage").dataset.initial).then(response => {
      if (!response.ok || response.redirected) throw Error("Map unavailable");
      return response.json();
    }).catch(error => { skyRequest = null; throw error; });
  }
  const sky = await skyRequest;
  if (!mapStarted && document.body.classList.contains("cosmos")) {
    startStarMap(sky);
    mapStarted = true;
    skyRequest = null;
  }
}
