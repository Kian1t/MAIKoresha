function createMapConnections(stage, stars, receive, invalidate, fitPath) {
  const panel = document.getElementById("connection-panel");
  const title = document.getElementById("connection-title");
  const status = document.getElementById("connection-status");
  const summary = document.getElementById("connection-summary");
  const list = document.getElementById("connection-steps");
  const distance = document.getElementById("circle-distance");
  const mode = document.getElementById("connection-mode");
  const personLabel = document.getElementById("connection-person");
  const choose = document.getElementById("choose-connection-person");
  const routeControl = document.getElementById("connection-route-control");
  const routePicker = document.getElementById("connection-route");
  const variantControl = document.getElementById("path-variant-control");
  const variantPicker = document.getElementById("path-variant");
  const moreVariants = document.getElementById("more-path-variants");
  const variants = new Map();
  let variantTarget, variantRequest;
  const back = document.getElementById("return-circle");
  const fit = document.getElementById("fit-path");
  const retry = document.getElementById("retry-path");
  const edit = document.getElementById("connection-profile");
  const highlighted = new Set(), routes = new Map(), steps = new Map();
  let edges = [], path = [], request, origin, selectedPerson, selectedRoute;
  let resultMessage = "", loading = false, prefix, refreshTimer, previousQuery;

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
    choose.textContent = selectedPerson ? "Выбрать другого на карте" : "Выбрать на карте";
    title.textContent = mode.selectedOptions[0].textContent +
      (selectedPerson && mode.value !== "from" ? " · " + selectedPerson.name : "");
  }
  function render() {
    highlighted.clear();
    if (origin) highlighted.add(origin);
    if (selectedPerson && mode.value !== "from") highlighted.add(selectedPerson.id);
    list.replaceChildren();
    const family = routes.get(selectedRoute) || (!routes.size ? prefix : null);
    const changedTarget = variantTarget !== selectedRoute;
    if (changedTarget) {
      variantTarget = selectedRoute;
      variantPicker.value = "";
      variantPicker.replaceChildren(new Option("Все кратчайшие пути", ""));
    }
    const alternatives = variants.get(selectedRoute);
    if (changedTarget && alternatives) populateVariants(alternatives);
    const chosen = variantPicker.value ? alternatives?.paths[Number(variantPicker.value) - 1] : null;
    const route = chosen || family;
    const shown = route ? [chosen || family] : [...routes.values()];
    if (prefix && !route) shown.push(prefix);
    const edgeIds = new Set();
    for (const chain of shown) {
      for (const id of chain.all_people) highlighted.add(id);
      for (const key of chain.all_steps) edgeIds.add(key);
    }
    edges = [...edgeIds].map(key => steps.get(key));
    path = route ? route.all_people : [];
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
    variantControl.hidden = !family || family.path_count === "1";
    moreVariants.hidden = variantControl.hidden || alternatives?.after === null;
    moreVariants.disabled = Boolean(variantRequest);
    moreVariants.textContent = alternatives ? "Ещё варианты путей" : "Открыть варианты путей";
    message(route ? (route === prefix ? resultMessage + " До посредника · " : "Итого · ") + handshakeLabel(route.total) +
      (family.path_count !== "1" ? " · Кратчайших путей: " + family.path_count + (chosen ? " · Выбран путь " + variantPicker.value : " · На карте все, ниже первый") : "") : resultMessage);
    invalidate();
  }
  async function refresh() {
    variantRequest?.abort();
    variantRequest = null;
    variants.clear();
    variantTarget = null;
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
    const personId = Number(document.getElementById("connection-person-id").value);
    selectedPerson = personId ? {id: personId, name: personLabel.textContent} : null;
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
    if (mode.value !== "from" && !selectedPerson) {
      resultMessage = mode.value === "via" ? "Нажмите звезду посредника на карте." : "Нажмите звезду конечного человека на карте.";
      render();
      return;
    }
    const url = new URL(stage.dataset.connections, location.href);
    url.search = clubBrowse.params();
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
      clubBrowse.setLens("connections");
    } else if (mode.value !== "from" && (!document.getElementById("connection-person-id").value || mode.value === "to")) {
      clubBrowse.selectPerson(person);
    } else if (routes.has(person.id)) {
      selectedRoute = person.id;
      render();
    } else {
      message(loading ? "Цепочки ещё загружаются." : "У этого участника нет цепочки на выбранной дистанции. Измените дистанцию или выберите «К кому-то».");
    }
  }
  retry.onclick = refresh;
  moreVariants.onclick = async () => {
    const target = selectedRoute;
    if (!target || variantRequest) return;
    const controller = new AbortController();
    variantRequest = controller;
    moreVariants.disabled = true;
    const state = variants.get(target) || {paths: [], after: 0};
    const url = new URL(stage.dataset.connections, location.href);
    url.search = clubBrowse.params();
    url.searchParams.set("variant_target", target);
    url.searchParams.set("after", state.after || 0);
    try {
      const response = await fetch(url, {signal: controller.signal});
      if (!response.ok || response.redirected) throw Error();
      const data = await response.json();
      if (controller.signal.aborted) return;
      state.paths.push(...data.routes);
      state.after = data.after;
      variants.set(target, state);
      if (selectedRoute === target) populateVariants(state);
    } catch {
      if (!controller.signal.aborted) message("Не удалось загрузить варианты. Повторите загрузку.");
    } finally {
      if (variantRequest === controller) {
        variantRequest = null;
        render();
      }
    }
  };
  function populateVariants(state) {
    const selected = variantPicker.value;
    variantPicker.replaceChildren(new Option("Все кратчайшие пути", ""));
    state.paths.forEach((route, i) => variantPicker.add(new Option("Путь " + (i + 1) + " · " +
      route.people.map(id => id === origin ? "Вы" : stars.get(id).person.name).join(" → "), String(i + 1))));
    variantPicker.value = selected;
  }
  variantPicker.onchange = render;
  choose.onclick = () => {
    clubBrowse.selectPerson(null);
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
      const route = [...routes.values()].find(chain => chain.all_steps.some(key => steps.get(key) === edge));
      if (!route) return;
      selectedRoute = route.target;
      render();
    } else {
      const edge = edges[best];
      const a = stars.get(edge.source).person, b = stars.get(edge.target).person;
      message((a.id === origin ? "Вы" : a.name) + " → " + b.name + " · +" + edge.cost + " · " +
        [edge.projects.map(project => project.title).join(", "), edge.group].filter(Boolean).join(" · "));
    }
  }
  new ResizeObserver(invalidate).observe(panel);
  return {highlighted, select, draw, pickEdge,
    toggle(active, own) {
      clearTimeout(refreshTimer);
      request?.abort();
      variantRequest?.abort();
      panel.hidden = !active;
      if (active) {
        origin = own?.person.id;
        const query = document.querySelector("#map-filters [name=q]").value;
        const typing = previousQuery !== undefined && query !== previousQuery;
        previousQuery = query;
        if (typing) refreshTimer = setTimeout(refresh, 160);
        else refresh();
      } else previousQuery = undefined;
    }
  };
}
