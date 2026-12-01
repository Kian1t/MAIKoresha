/* One set of controls and URL parameters for the map and the directory. */
const clubBrowse = (() => {
  const panel = document.getElementById("map-search");
  const form = document.getElementById("map-filters");
  const lens = document.getElementById("browse-lens");
  const mode = document.getElementById("connection-mode");
  const personId = document.getElementById("connection-person-id");
  const personLabel = document.getElementById("connection-person");
  const project = document.getElementById("project-jump");
  const query = document.getElementById("connection-person-query");
  const results = document.getElementById("connection-person-results");
  const retry = document.getElementById("retry-index");
  let index, indexRequest, timer, request;

  function params() {
    const values = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      if (key !== "search" && value.trim() && !(key === "lens" && value === "overview")) values.append(key, value.trim());
    }
    return values;
  }
  function controls() {
    panel.dataset.mode = lens.value;
    for (const button of panel.querySelectorAll("[data-mode]")) {
      button.setAttribute("aria-pressed", String(button.dataset.mode === lens.value));
    }
    document.getElementById("project-control").hidden = lens.value !== "projects";
    project.disabled = lens.value !== "projects";
    document.getElementById("connections-hint").hidden = lens.value !== "connections";
    for (const id of ["connection-mode", "circle-distance", "connection-type", "connection-person-id"]) {
      document.getElementById(id).disabled = lens.value !== "connections";
    }
    personId.disabled ||= mode.value === "from";
    document.getElementById("connection-person-control").hidden = mode.value === "from";
    document.getElementById("connection-distance-label").textContent = mode.value === "to" ? "Предел поиска" : "Дистанция от меня";
    document.getElementById("connection-instruction").textContent = mode.value === "via" ?
      "Цепочки идут через выбранного человека. Навыки и другие фильтры применяются к конечным участникам." :
      "Навыки и другие фильтры применяются к конечным участникам. Промежуточные люди помогают объяснить путь.";
    const availability = form.elements.availability.value;
    document.getElementById("opportunity-hint").hidden = !availability;
    retry.hidden = true;
    if (lens.value === "projects" || ["recruiting", "either"].includes(availability)) loadProjects();
  }
  function changed(event) {
    controls();
    document.dispatchEvent(new CustomEvent("browse:change", {
      detail: {params: params().toString(), typing: event?.type === "input"}
    }));
  }
  function setLens(value, projectId) {
    lens.value = value;
    if (projectId !== undefined) project.value = projectId;
    changed();
  }
  function selectPerson(person) {
    clearTimeout(timer);
    request?.abort();
    personId.value = person?.id || "";
    personLabel.textContent = person?.name || "Человек ещё не выбран";
    results.replaceChildren();
    query.value = "";
    changed();
  }
  async function loadProjects() {
    if (index) return index;
    if (!indexRequest) {
      indexRequest = fetch(project.dataset.index).then(async response => {
        if (!response.ok || response.redirected) throw Error();
        index = (await response.json()).projects;
        const selected = project.value;
        project.replaceChildren(new Option("Выберите проект", ""));
        for (const p of index) project.add(new Option(p.title, String(p.id)));
        project.value = selected;
        document.dispatchEvent(new CustomEvent("browse:projects", {detail: index}));
        return index;
      }).catch(() => { retry.hidden = false; return null; }).finally(() => { indexRequest = null; });
    }
    return indexRequest;
  }
  retry.onclick = loadProjects;
  panel.querySelector("#map-mode").addEventListener("click", event => {
    const button = event.target.closest("[data-mode]");
    if (button) setLens(button.dataset.mode);
  });
  panel.addEventListener("change", event => {
    if (event.target.form === form && event.target !== form.elements.q) changed();
  });
  form.elements.q.addEventListener("input", changed);
  query.addEventListener("input", () => {
    clearTimeout(timer);
    request?.abort();
    results.replaceChildren();
    if (!query.value.trim()) return;
    timer = setTimeout(async () => {
      const current = new AbortController();
      request = current;
      const url = new URL(query.dataset.url, location.href);
      url.searchParams.set("q", query.value);
      try {
        const response = await fetch(url, {signal: current.signal});
        if (!response.ok || response.redirected) throw Error();
        const data = await response.json();
        if (current.signal.aborted) return;
        for (const person of data.people) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = person.name + (person.study_group ? " · " + person.study_group : "");
          button.onclick = () => selectPerson(person);
          results.append(button);
        }
        if (!data.people.length) results.textContent = "Никого не нашли.";
      } catch {
        if (!current.signal.aborted) results.textContent = "Не удалось найти людей. Повторите поиск.";
      }
    }, 180);
  });
  function reset() {
    clearTimeout(timer);
    request?.abort();
    query.value = "";
    results.replaceChildren();
    for (const element of form.elements) {
      if (element.type === "checkbox") element.checked = false;
      else if (element.name && element.name !== "search") element.value = "";
    }
    lens.value = "overview";
    mode.value = "from";
    document.getElementById("connection-type").value = "all";
    document.getElementById("circle-distance").value = "1";
    personLabel.textContent = "";
    changed();
  }
  controls();
  return {params, setLens, selectPerson, loadProjects, reset};
})();
