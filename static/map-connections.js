function createMapConnections(stage, stars, receive, invalidate, fitPath) {
  const panel = document.getElementById("connection-panel");
  const title = document.getElementById("connection-title");
  const status = document.getElementById("connection-status");
  const summary = document.getElementById("connection-summary");
  const list = document.getElementById("connection-steps");
  const distance = document.getElementById("circle-distance");
  const kind = document.getElementById("connection-type");
  const mode = document.getElementById("connection-mode");
  const personControl = document.getElementById("connection-person-control");
  const personLabel = document.getElementById("connection-person");
  const choose = document.getElementById("choose-connection-person");
  const instruction = document.getElementById("connection-instruction");
  const routeControl = document.getElementById("connection-route-control");
  const routePicker = document.getElementById("connection-route");
  const back = document.getElementById("return-circle");
  const fit = document.getElementById("fit-path");
  const retry = document.getElementById("retry-path");
  const edit = document.getElementById("connection-profile");
  const highlighted = new Set(), routes = new Map(), steps = new Map();
  let edges = [], path = [], request, origin, selectedPerson, selectedRoute, choosing = false;
  let resultMessage = "", loading = false, prefix;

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
  function handshakeLabel(count) {
    const last = count % 10, tens = count % 100;
    const word = tens >= 11 && tens <= 14 ? "рукопожатий" :
      last === 1 ? "рукопожатие" : last >= 2 && last <= 4 ? "рукопожатия" : "рукопожатий";
    return count + " " + word;
  }
  function controls() {
    personControl.hidden = mode.value === "from";
    personLabel.textContent = selectedPerson?.name || "Человек ещё не выбран";
    choose.textContent = selectedPerson ? "Выбрать другого на карте" : "Выбрать на карте";
    document.getElementById("connection-distance-label").textContent =
      mode.value === "to" ? "Предел поиска" : "Дистанция от меня";
    instruction.textContent = mode.value === "via" ?
      "Сначала кратчайший путь до посредника, затем дальше без возврата к пройденным людям. Выберите результат, чтобы увидеть всю цепочку." :
      mode.value === "to" ? "Выберите конечного человека на карте. Найдём путь в пределах выбранной суммы." :
      "Выберите человека, чтобы выделить всю цепочку от вас.";
    title.textContent = mode.selectedOptions[0].textContent +
      (selectedPerson && mode.value !== "from" ? " · " + selectedPerson.name : "");
  }
  function render() {
    highlighted.clear();
    if (origin) highlighted.add(origin);
    if (selectedPerson && mode.value !== "from") highlighted.add(selectedPerson.id);
    list.replaceChildren();
    const route = routes.get(selectedRoute) || (!routes.size ? prefix : null);
    const shown = route ? [route] : [...routes.values()];
    if (prefix && !route) shown.push(prefix);
    const edgeIds = new Set();
    for (const chain of shown) {
      for (const id of chain.people) highlighted.add(id);
      for (const key of chain.steps) edgeIds.add(key);
    }
    edges = [...edgeIds].map(key => steps.get(key));
    path = route ? route.people : [];
    for (const key of route?.steps || []) {
      const step = steps.get(key);
      const a = stars.get(step.source).person, b = stars.get(step.target).person;
      const row = document.createElement("li");
      row.tabIndex = -1;
      row.append(link(a.id === origin ? "Вы" : a.name, a.url), " → ", link(b.name, b.url), " · +" + step.cost);
      if (step.projects.length) {
        const reason = document.createElement("div");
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
    list.hidden = !route?.steps.length;
    fit.hidden = !path.length;
    back.hidden = !selectedRoute || mode.value === "to";
    back.textContent = mode.value === "via" ? "Все цепочки через посредника" : "Все цепочки от меня";
    routeControl.hidden = mode.value === "to" || !routes.size;
    routePicker.value = route ? String(route.target) : "";
    message(route ? (route === prefix ? resultMessage + " До посредника · " : "Итого · ") + handshakeLabel(route.total) : resultMessage);
    invalidate();
  }
  async function refresh() {
    request?.abort();
    request = new AbortController();
    const controller = request;
    routes.clear();
    steps.clear();
    selectedRoute = null;
    prefix = null;
    routePicker.replaceChildren(new Option("Все цепочки", ""));
    retry.hidden = true;
    edit.hidden = Boolean(origin);
    controls();
    if (!origin) {
      resultMessage = "Заполните профиль, чтобы увидеть свою звезду и связи.";
      render();
      return;
    }
    if (!distance.checkValidity() || !distance.value) {
      resultMessage = "Выберите целое число от 1 до 12.";
      render();
      return;
    }
    if (mode.value !== "from" && (!selectedPerson || choosing)) {
      resultMessage = mode.value === "via" ? "Нажмите звезду посредника на карте." : "Нажмите звезду конечного человека на карте.";
      render();
      return;
    }
    const url = new URL(stage.dataset.connections, location.href);
    url.searchParams.set("type", kind.value);
    url.searchParams.set("mode", mode.value);
    url.searchParams.set("distance", distance.value);
    if (mode.value !== "from") url.searchParams.set("person", selectedPerson.id);
    loading = true;
    resultMessage = "Ищем цепочки…";
    render();
    try {
      let after = null;
      do {
        if (after !== null) url.searchParams.set("after", after);
        const response = await fetch(url, {signal: controller.signal});
        if (!response.ok || response.redirected) throw Error();
        const data = await response.json();
        if (controller.signal.aborted) return;
        if (data.needs_profile) {
          origin = null;
          refresh();
          return;
        }
        receive(data.people);
        for (const [key, step] of Object.entries(data.steps)) steps.set(key, step);
        prefix = data.prefix;
        for (const route of data.routes) {
          routes.set(route.target, route);
          routePicker.add(new Option(stars.get(route.target).person.name, String(route.target)));
        }
        after = data.after;
        if (mode.value === "to") {
          selectedRoute = data.routes[0]?.target;
          resultMessage = "Не нашли путь в пределах " + handshakeLabel(Number(distance.value)) + " с этим фильтром.";
        } else if (data.reason === "mediator_unreachable") {
          resultMessage = "Не нашли связь с посредником в пределах " + handshakeLabel(Number(distance.value)) + " с этим фильтром.";
        } else {
          resultMessage = data.total ? handshakeLabel(Number(distance.value)) + " · Участников: " + data.total +
            (after !== null ? " · Загружено цепочек: " + routes.size : "") :
            "На дистанции " + handshakeLabel(Number(distance.value)) + " цепочек нет.";
        }
        render();
      } while (after !== null);
    } catch {
      if (controller.signal.aborted) return;
      retry.hidden = false;
      resultMessage = "Не удалось загрузить все цепочки. Повторите загрузку.";
      render();
    } finally {
      if (request === controller) loading = false;
    }
  }
  function select(person) {
    if (person.id === origin) {
      mode.value = "from";
      choosing = false;
      refresh();
    } else if (mode.value !== "from" && (choosing || !selectedPerson || mode.value === "to")) {
      selectedPerson = person;
      choosing = false;
      refresh();
    } else if (routes.has(person.id)) {
      selectedRoute = person.id;
      render();
    } else {
      message(loading ? "Цепочки ещё загружаются." : "У этого участника нет цепочки на выбранной дистанции. Измените дистанцию или выберите «К кому-то».");
    }
  }
  mode.onchange = () => { choosing = mode.value !== "from" && !selectedPerson; refresh(); };
  distance.onchange = kind.onchange = retry.onclick = refresh;
  choose.onclick = () => {
    choosing = true;
    refresh();
    document.dispatchEvent(new CustomEvent("map:close-search"));
  };
  routePicker.onchange = () => { selectedRoute = Number(routePicker.value) || null; render(); };
  back.onclick = () => { selectedRoute = null; render(); title.focus({preventScroll: true}); };
  fit.onclick = () => fitPath(path.map(id => stars.get(id)), panel.offsetTop);

  function draw(pen, width, top) {
    pen.save();
    pen.lineWidth = 2;
    for (const edge of edges) {
      const a = stars.get(edge.source), b = stars.get(edge.target);
      if (!a || !b) continue;
      pen.setLineDash(edge.cost === 1 ? [] : [5, 6]);
      pen.strokeStyle = edge.cost === 1 ? "#ffe0a6" : "#acd7ef";
      pen.beginPath();
      pen.moveTo(a.sx, a.sy);
      pen.lineTo(b.sx, b.sy);
      pen.stroke();
    }
    pen.restore();
    if (path.length) {
      const fits = path.every(id => {
        const s = stars.get(id);
        return s && s.sx >= 20 && s.sx <= width-20 && s.sy >= top+20 && s.sy <= panel.offsetTop-20;
      });
      fit.style.visibility = fits ? "hidden" : "visible";
    }
  }
  function pickEdge(x, y) {
    let best, nearest = 8;
    for (const [i, edge] of edges.entries()) {
      const a = stars.get(edge.source), b = stars.get(edge.target);
      if (!a || !b) continue;
      const dx = b.sx-a.sx, dy = b.sy-a.sy, length = dx*dx+dy*dy;
      if (!length) continue;
      const t = Math.max(0, Math.min(1, ((x-a.sx)*dx + (y-a.sy)*dy) / length));
      const gap = Math.hypot(x-a.sx-t*dx, y-a.sy-t*dy);
      if (gap < nearest) { best = i; nearest = gap; }
    }
    if (best === undefined) return;
    if (!selectedRoute && routes.size) {
      const edge = edges[best];
      const route = [...routes.values()].find(chain => chain.steps.some(key => steps.get(key) === edge));
      selectedRoute = route.target;
      render();
    } else {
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
        refresh();
      }
    }
  };
}
