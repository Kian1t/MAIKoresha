(() => {
  const stage = document.getElementById("star-stage");
  const canvas = document.getElementById("connections");
  const lines = canvas.getContext("2d");
  const territoryCanvas = document.getElementById("territories");
  const territoryPaint = territoryCanvas.getContext("2d");
  const layer = document.getElementById("stars");
  const card = document.getElementById("star-card");
  const profileLink = card.querySelector(".card-profile");
  let selected = null;
  let pinned = false;
  let closeTimer;

  function closeCard(returnFocus = false) {
    clearTimeout(closeTimer);
    if (!selected) return;
    const previous = selected.el;
    previous.setAttribute("aria-expanded", "false");
    selected = null;
    pinned = false;
    card.hidden = true;
    if (returnFocus) previous.focus({preventScroll: true});
  }

  function placeCard() {
    const gap = 18;
    const width = card.offsetWidth, height = card.offsetHeight;
    const right = selected.sx + gap;
    const x = right + width + 8 <= w ? right : selected.sx - gap - width;
    card.style.left = Math.max(8, Math.min(w - width - 8, x)) + "px";
    card.style.top = Math.max(8, Math.min(h - height - 8, selected.sy - height / 2)) + "px";
  }

  function openCard(item, person, pin = true) {
    clearTimeout(closeTimer);
    if (!pin && pinned) return;
    if (selected === item && pinned) { closeCard(true); return; }
    closeCard();
    selected = item;
    pinned = pin;
    item.el.setAttribute("aria-expanded", "true");
    card.querySelector("h2").textContent = person.name;
    card.querySelector(".card-group").textContent = person.group || "Группа пока не указана";
    const skills = card.querySelector(".card-skills");
    skills.replaceChildren(...person.skills.map(name => {
      const tag = document.createElement("span");
      tag.textContent = name;
      return tag;
    }));
    if (!person.skills.length) skills.textContent = "Навыки пока не указаны";
    profileLink.href = person.url;
    const previews = (person.projects || []).map(id => document.getElementById("map-project-" + id).content.cloneNode(true));
    card.querySelector(".team-badge").hidden = previews.length === 0;
    card.querySelector(".card-projects").replaceChildren(...previews);
    card.hidden = false;
    card.scrollTop = 0;
    placeCard();
    if (pin) profileLink.focus({preventScroll: true});
    draw();
  }
  card.querySelector(".card-close").onclick = () => closeCard(true);
  function leavePreview() {
    clearTimeout(closeTimer);
    if (!pinned) closeTimer = setTimeout(() => {
      if (!card.contains(document.activeElement)) closeCard();
    }, 260);
  }
  card.addEventListener("pointerenter", () => clearTimeout(closeTimer));
  card.addEventListener("pointerleave", leavePreview);
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && selected) { e.preventDefault(); closeCard(true); }
  });
  document.addEventListener("pointerdown", e => {
    if (!card.contains(e.target) && !e.target.closest(".map-star")) closeCard();
  });
  card.addEventListener("focusout", e => {
    if (e.relatedTarget && e.relatedTarget !== selected?.el && !card.contains(e.relatedTarget)) closeCard();
  });
  let nodes, edges, ordered, extentY, terrainWidth, terrainHeight;
  function loadPeople() {
    closeCard();
    layer.replaceChildren();
    const people = JSON.parse(document.getElementById("map-people").textContent);
    const self = people.find(person => person.self);
    const key = p => JSON.stringify([p.year, p.group.toLocaleLowerCase("ru")]);
    const groups = new Map();
    for (const person of people) {
      const id = key(person);
      if (!groups.has(id)) groups.set(id, {people: [], year: person.year, group: person.group, label: person.group_label});
      groups.get(id).people.push(person);
    }
    const own = groups.get(key(self));
    const rest = [...groups.values()].filter(g => g !== own).sort((a,b) =>
      (a.year ?? 99) - (b.year ?? 99) || a.group.localeCompare(b.group, "ru"));
    nodes = [];
    edges = [];
    const golden = Math.PI * (3 - Math.sqrt(5));
    function node(x, y, el, fixed=false) {
      layer.append(el);
      const item = {x, y, el, fixed, phase: nodes.length * golden};
      nodes.push(item);
      return item;
    }

    // Put the viewer at the origin. Reserve more space for larger groups.
    ordered = [own, ...rest];
    const radii = ordered.map(g => 65 + 40 * Math.sqrt(g.people.length));
    const totalWeight = radii.slice(1).reduce((sum, r) => sum + r, 0);
    const orbit = Math.max(290, totalWeight / Math.PI * 1.45, radii[0] + Math.max(...radii) + 80);
    let arc = 0;
    const previousGroup = new Map();
    const palette = [253, 209, 23, 311, 77, 190, 347];
    for (const [i, group] of ordered.entries()) {
      const ownGroup = i === 0;
      group.hue = ownGroup ? 166 : palette[(i - 1) % palette.length];
      group.members = [];
      const angle = -.64 + 2 * Math.PI * arc / (totalWeight || 1);
      arc += ownGroup ? 0 : radii[i];
      const cx = ownGroup ? -69 : orbit * Math.cos(angle);
      const cy = ownGroup ? -52 : orbit * Math.sin(angle);
      const label = document.createElement("span");
      label.className = "map-label";
      label.style.setProperty("--territory-hue", group.hue);
      label.textContent = group.label || "";
      label.title = group.group;
      label.setAttribute("aria-label", group.group);
      label.hidden = !group.group;
      const hub = node(cx, cy, label, true);
      group.hub = hub;
      if (group.group && group.year) {
        if (previousGroup.has(group.year)) edges.push([previousGroup.get(group.year), hub]);
        previousGroup.set(group.year, hub);
      }
      const peers = group.people.filter(p => !p.self);
      for (const person of group.people) {
        const j = peers.indexOf(person);
        const radius = 65 + 40 * Math.sqrt(j + 1);
        const theta = 2.7 + j * golden;
        const link = document.createElement("button");
        link.type = "button";
        link.setAttribute("aria-controls", "star-card");
        link.setAttribute("aria-haspopup", "dialog");
        link.setAttribute("aria-expanded", "false");
        link.className = "map-star " + (person.self ? "self" : ownGroup ? "peer" : "other");
        link.style.setProperty("--territory-hue", group.hue);
        const caption = document.createElement("span");
        caption.className = "star-name";
        caption.textContent = person.self ? "Вы" : person.name;
        link.setAttribute("aria-label", person.self ? "Вы · " + person.name : person.name + " · " + person.group);
        link.title = person.name;
        const core = document.createElement("i");
        core.className = "star-core";
        link.append(core, caption);
        const item = node(person.self ? 0 : cx + radius*Math.cos(theta), person.self ? 0 : cy + radius*Math.sin(theta), link, person.self);
        item.person = person;
        group.members.push(item);
        if (group.group) edges.push([hub, item]);
        link.addEventListener("click", () => openCard(item, person));
        link.addEventListener("pointerenter", event => {
          if (event.pointerType === "mouse") openCard(item, person, false);
        });
        link.addEventListener("pointerleave", () => {
          if (selected === item) leavePreview();
        });
        link.addEventListener("focus", () => {
          if (link.matches(":focus-visible") && (item.sx < 35 || item.sx > w-35 || item.sy < 55 || item.sy > h-55)) {
            moveCamera(zoom, -item.x * factor(), -item.y * factor());
          }
        });
      }
    }
    for (const [year, hub] of previousGroup) {
      const next = ordered.find(g => g.year === year + 1);
      if (next) edges.push([hub, next.hub]);
    }
    buildTerritories(ordered);

    const extentX=Math.max(180,...nodes.map(n=>Math.abs(n.x)+44));
    extentY=Math.max(130,...nodes.map(n=>Math.abs(n.y)+35));
    terrainWidth = Math.max(extentX, ...ordered.map(group => group.extentX + 10));
    terrainHeight = Math.max(extentY, ...ordered.map(group => group.extentY + 10));
  }

  let w=1,h=1, zoom=1, panX=0,panY=0,t=0, frame=0;
  let cameraMove = null;
  let lastTerrainView = "";
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  function factor(){ return zoom*Math.min(1.35,(w*.48)/terrainWidth,(h*.37)/extentY,(h*.48)/terrainHeight); }
  function draw(){
    lines.clearRect(0,0,w,h);
    const f=factor();
    const view = [w,h,panX,panY,f].join(",");
    if (view !== lastTerrainView) {
      territoryPaint.clearRect(0, 0, w, h);
      paintTerritories(territoryPaint, ordered, w / 2 + panX, h / 2 + panY, f);
      lastTerrainView = view;
    }
    for(const n of nodes){
      if (n.el.hidden) continue;
      const drift=n.fixed || reduced.matches ? 0 : 3.8;
      n.sx=w/2+panX+(n.x+drift*Math.sin(t*.00023+n.phase))*f;
      n.sy=h/2+panY+(n.y+drift*Math.cos(t*.00019+n.phase))*f;
      const anchor=n.el.classList.contains("map-label") ? "translate(var(--label-offset,0%), -50%)" : "translate(-50%,-50%)";
      n.el.style.transform="translate("+n.sx+"px,"+n.sy+"px) "+anchor;
    }
    for(const [a,b] of edges){
      if (a.el.hidden || b.el.hidden) continue;
      const active=a===selected || b===selected || a.el.matches(":hover,:focus-visible") || b.el.matches(":hover,:focus-visible");
      lines.shadowBlur=active ? 10 : 4;
      lines.shadowColor=active ? "#8adaff" : "#689ee0";
      lines.strokeStyle=active ? "rgba(171,227,255,.83)" : "rgba(154,187,225,.27)";
      lines.lineWidth=active ? 1 : .75;
      lines.beginPath();lines.moveTo(a.sx,a.sy);lines.lineTo(b.sx,b.sy);lines.stroke();
    }
    if (selected) placeCard();
  }
  function resize(){
    w=Math.max(1,stage.clientWidth);h=Math.max(1,stage.clientHeight);
    const d=Math.min(devicePixelRatio||1,2);
    canvas.width=w*d;canvas.height=h*d;lines.setTransform(d,0,0,d,0,0);
    territoryCanvas.width=w*d;territoryCanvas.height=h*d;territoryPaint.setTransform(d,0,0,d,0,0);
    lastTerrainView = "";
    draw();
  }
  function tick(time){
    if (cameraMove) {
      const move = cameraMove;
      const progress = Math.min(1, (time - move.start) / 270);
      const ease = 1 - Math.pow(1 - Math.max(0, progress), 3);
      zoom = move.fromZoom + (move.zoom - move.fromZoom) * ease;
      panX = move.fromX + (move.x - move.fromX) * ease;
      panY = move.fromY + (move.y - move.fromY) * ease;
      if (progress === 1) cameraMove = null;
      t = time;
      draw();
    } else if(time-t>40){ t=time;draw(); }
    frame=requestAnimationFrame(tick);
  }
  function motion(){
    cancelAnimationFrame(frame);
    if(!reduced.matches && !document.hidden) frame=requestAnimationFrame(tick);
    else {
      if (cameraMove) { zoom = cameraMove.zoom; panX = cameraMove.x; panY = cameraMove.y; cameraMove = null; }
      draw();
    }
  }
  function moveCamera(next, x, y) {
    document.getElementById("scale").textContent = Math.round(next * 100) + "%";
    if (reduced.matches || document.hidden) {
      cameraMove = null;
      zoom = next; panX = x; panY = y; draw();
      return;
    }
    cameraMove = {start:performance.now(), fromZoom:zoom, fromX:panX, fromY:panY, zoom:next, x, y};
  }
  function zoomBy(multiplier, x=0, y=0) {
    const next = Math.max(.5, Math.min(4, (cameraMove?.zoom ?? zoom) * multiplier));
    moveCamera(next, x + (panX - x) * next / zoom, y + (panY - y) * next / zoom);
  }
  document.getElementById("zoom-in").onclick=()=>zoomBy(1.25);
  document.getElementById("zoom-out").onclick=()=>zoomBy(1/1.25);
  document.getElementById("center").onclick=()=>moveCamera(1,0,0);
  document.addEventListener("map:matches", event => {
    const matches = event.detail;
    lastTerrainView = "";
    for (const item of nodes) {
      if (item.person) item.el.hidden = matches !== null && !matches.has(item.person.url);
    }
    for (const group of ordered) {
      group.hub.el.hidden = !group.group ||
        (matches !== null && !group.people.some(person => matches.has(person.url)));
    }
    if (selected?.el.hidden) closeCard();
    moveCamera(1,0,0);
    draw();
  });
  stage.addEventListener("wheel",e=>{
    e.preventDefault(); const r=stage.getBoundingClientRect();
    zoomBy(e.deltaY<0?1.12:1/1.12,e.clientX-r.left-w/2,e.clientY-r.top-h/2);
  },{passive:false});
  let drag=null;
  stage.addEventListener("pointerdown",e=>{
    if(e.button!==0 || e.target.closest(".map-star")) return;
    cameraMove = null;
    document.getElementById("scale").textContent = Math.round(zoom * 100) + "%";
    stage.setPointerCapture(e.pointerId);drag={id:e.pointerId,x:e.clientX-panX,y:e.clientY-panY};stage.classList.add("dragging");
  });
  stage.addEventListener("pointermove",e=>{
    if(drag && e.pointerId===drag.id){panX=e.clientX-drag.x;panY=e.clientY-drag.y;draw();}
  });
  stage.addEventListener("lostpointercapture",()=>{drag=null;stage.classList.remove("dragging");});
  loadPeople();
  document.addEventListener("map:page", () => {
    loadPeople();
    lastTerrainView = "";
    moveCamera(1, 0, 0);
    draw();
  });
  new ResizeObserver(resize).observe(stage);
  document.addEventListener("visibilitychange",motion);
  reduced.addEventListener("change",motion);resize();motion();
})();
