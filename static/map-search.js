(() => {
  const panel = document.getElementById("map-search");
  const trigger = document.getElementById("club-search");
  const form = document.getElementById("map-filters");
  const reset = document.getElementById("reset-search");
  const results = document.getElementById("catalog-results");
  const directory = document.getElementById("nav-directory");
  const directoryPath = directory.pathname;
  const status = document.getElementById("search-status");
  const query = form.elements.q;
  let pending;
  let timer;

  function syncMap() {
    const catalog = results.querySelector(".map-catalog");
    const filtered = catalog.dataset.filtered === "true";
    const links = [...catalog.querySelectorAll(".catalog-person")];
    const matches = filtered ? new Set(links.map(link => link.pathname)) : null;
    document.dispatchEvent(new CustomEvent("map:matches", {detail: matches}));
    reset.hidden = !filtered;
    const count = form.querySelectorAll("[name=skill]:checked").length;
    document.getElementById("skill-count").textContent = count || "";
    status.textContent = filtered ? "Найдено участников: " + links.length : "";
  }

  function filters() {
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      if (key !== "search" && value.trim()) params.append(key, value.trim());
    }
    return params;
  }

  async function refresh() {
    const params = filters();
    const mapUrl = new URL(form.action);
    mapUrl.search = params;
    mapUrl.searchParams.set("search", "1");
    const endpoint = new URL(form.dataset.resultsUrl, location.href);
    endpoint.search = params;
    const request = new AbortController();
    pending = request;
    results.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(endpoint, {signal: request.signal});
      if (!response.ok || response.redirected) throw new Error("Search unavailable");
      const html = await response.text();
      if (request.signal.aborted) return;
      const template = document.createElement("template");
      template.innerHTML = html;
      const catalog = template.content.querySelector(".map-catalog");
      if (!catalog) throw new Error("Missing catalog");
      catalog.open = true;
      results.replaceChildren(catalog);
      history.replaceState(null, "", mapUrl);
      directory.href = directoryPath + (params.size ? "?" + params : "");
      syncMap();
    } catch (error) {
      if (!request.signal.aborted) location.assign(mapUrl);
    } finally {
      if (pending === request) results.removeAttribute("aria-busy");
    }
  }

  function schedule(delay = 0) {
    clearTimeout(timer);
    pending?.abort();
    timer = setTimeout(refresh, delay);
  }
  query.addEventListener("input", () => schedule(160));
  form.addEventListener("change", event => {
    if (event.target !== query) schedule();
  });
  form.addEventListener("submit", event => { event.preventDefault(); schedule(); });
  reset.addEventListener("click", event => {
    event.preventDefault();
    query.value = "";
    for (const select of form.querySelectorAll("select")) select.value = "";
    for (const box of form.querySelectorAll(":checked[type=checkbox]")) box.checked = false;
    query.focus({preventScroll:true});
    schedule();
  });

  trigger.addEventListener("click", event => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (!panel.hidden) {
      location.assign(form.action);
      return;
    }
    history.pushState(null, "", trigger.href);
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    query.focus();
  });
  panel.addEventListener("keydown", event => {
    if (event.key === "Escape") panel.querySelector(".search-close").click();
  });
  window.addEventListener("popstate", () => location.reload());
  syncMap();
})();
