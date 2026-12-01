(() => {
  const panel = document.getElementById("map-search");
  const trigger = document.getElementById("club-search");
  const form = document.getElementById("map-filters");
  const reset = document.getElementById("reset-search");
  const results = document.getElementById("catalog-results");
  const viewLinks = document.querySelectorAll("[data-people-view]");
  const gridResults = document.getElementById("directory-results");
  const close = panel.querySelector(".search-close");
  const status = document.getElementById("search-status");
  const query = form.elements.q;
  const retry = document.getElementById("retry-people");
  const isMap = !gridResults;
  let pending;
  let timer;

  function syncResults() {
    const catalog = results.querySelector(".map-catalog");
    const filtered = catalog.dataset.filtered === "true";
    const total = catalog.querySelector(".result-count").textContent;
    if (gridResults) {
      document.getElementById("directory-count").textContent = "Найдено участников: " + total;
      document.getElementById("match-count").textContent = filtered ? "Найдено: " + total : "";
    }
    reset.hidden = !filtered;
    const count = form.querySelectorAll("[name=skill]:checked").length;
    document.getElementById("skill-count").textContent = count || "";
    if (!gridResults) status.textContent = filtered ? "Найдено участников: " + total : "";
  }

  function filters() {
    return clubBrowse.params();
  }

  function viewUrl(params, open) {
    const url = new URL(form.action);
    url.search = params;
    if (open || params.size) url.searchParams.set("search", open ? "1" : "0");
    return url;
  }

  function syncNavigation(params, push = false) {
    const url = viewUrl(params, !panel.hidden);
    for (const link of viewLinks) link.search = url.search;
    const switchLink = panel.querySelector('[data-browse-switch]');
    const switchParams = new URLSearchParams(params);
    switchParams.set('search', '0');
    switchLink.search = switchParams;
    trigger.href = viewUrl(params, panel.hidden);
    trigger.dataset.filtered = String(params.size > 0 || isMap && document.getElementById("star-stage").dataset.mode !== "overview");
    close.href = viewUrl(params, false);
    if (push) history.pushState(null, "", url);
    else history.replaceState(null, "", url);
  }

  function readBatch(root) {
    const catalog = root.querySelector(".map-catalog");
    const grid = root.querySelector(".people-grid");
    if (!catalog || (gridResults && !grid)) throw new Error("Missing results");
    const stars = root.querySelector("#map-matches");
    return {catalog, grid, stars: stars ? JSON.parse(stars.textContent) : []};
  }

  async function fetchBatch(params, number, signal) {
    const endpoint = new URL(form.dataset.resultsUrl, location.href);
    endpoint.search = params;
    endpoint.searchParams.set("batch", number);
    const response = await fetch(endpoint, {signal, headers: {"X-Requested-With": "XMLHttpRequest"}});
    if (!response.ok || response.redirected) throw new Error("Search unavailable");
    const template = document.createElement("template");
    template.innerHTML = await response.text();
    return readBatch(template.content);
  }

  function filterLabel() {
    const labels = [];
    if (query.value.trim()) labels.push(query.value.trim());
    for (const select of form.querySelectorAll("select")) if (select.value) labels.push(select.selectedOptions[0].textContent);
    for (const box of form.querySelectorAll("[name=skill]:checked")) labels.push(box.parentElement.textContent.trim());
    return labels.join(" · ");
  }

  async function refresh(params, initial = null) {
    const request = new AbortController();
    pending = request;
    retry.hidden = true;
    results.setAttribute("aria-busy", "true");
    try {
      let batch = initial || await fetchBatch(params, 1, request.signal);
      let first = true;
      const seen = new Set();
      while (!request.signal.aborted) {
        const next = Number(batch.catalog.dataset.nextBatch);
        if (batch.grid && !(first && initial)) {
          batch.grid.querySelectorAll("details.project-peek").forEach(enableProjectPeek);
        }
        if (first) {
          if (!initial) {
            if (isMap) batch.catalog.open = results.querySelector("details.map-catalog")?.open ?? false;
            results.replaceChildren(batch.catalog);
            if (gridResults) gridResults.replaceChildren(batch.grid);
          }
          for (const row of (batch.grid || batch.catalog).querySelectorAll("[data-person]")) seen.add(row.dataset.person);
          syncResults();
        } else {
          const list = gridResults ? gridResults.firstElementChild : results.querySelector(".map-catalog ul");
          for (const row of (batch.grid || batch.catalog).querySelectorAll("[data-person]")) {
            if (seen.has(row.dataset.person)) continue;
            seen.add(row.dataset.person);
            list.append(row);
          }
        }
        if (isMap) document.dispatchEvent(new CustomEvent("map:matches", {
          detail: {people: batch.stars, filtered: batch.catalog.dataset.filtered === "true", first,
            total: batch.catalog.querySelector(".result-count").textContent, label: filterLabel()}
        }));
        if (!next) break;
        first = false;
        batch = await fetchBatch(params, next, request.signal);
      }
    } catch (error) {
      if (!request.signal.aborted) {
        retry.hidden = false;
        if (isMap) document.dispatchEvent(new CustomEvent("map:filter-error"));
      }
    } finally {
      if (pending === request) results.removeAttribute("aria-busy");
    }
  }

  function schedule(delay = 0) {
    if (isMap) document.dispatchEvent(new CustomEvent("map:filter-pending", {detail: {label: filterLabel(), filtered: filters().size > 0}}));
    clearTimeout(timer);
    pending?.abort();
    const params = filters();
    syncNavigation(params);
    timer = setTimeout(() => refresh(params), delay);
  }
  document.addEventListener("browse:change", event => schedule(event.detail.typing ? 160 : 0));
  form.addEventListener("submit", event => { event.preventDefault(); schedule(); });
  function clearFilters() {
    clubBrowse.reset();
  }
  reset.addEventListener("click", event => { event.preventDefault(); clearFilters(); });
  document.addEventListener("map:reset-filters", clearFilters);

  function toggleSearch(event) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    panel.hidden = !panel.hidden;
    trigger.setAttribute("aria-expanded", String(!panel.hidden));
    const params = filters();
    syncNavigation(params, true);
    if (panel.hidden) {
      trigger.focus({preventScroll:true});
    } else {
      if (isMap && !results.firstElementChild && !pending) refresh(filters());
      if (isMap) panel.querySelector('[data-mode][aria-pressed="true"]').focus({preventScroll:true});
      else query.focus();
    }
  }
  trigger.addEventListener("click", toggleSearch);
  close.addEventListener("click", toggleSearch);
  document.addEventListener("map:close-search", () => { if (!panel.hidden) close.click(); });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !panel.hidden) panel.querySelector(".search-close").click();
  });
  window.addEventListener("popstate", () => location.reload());
  retry.addEventListener("click", () => schedule());
  const url = new URL(location.href);
  const startedOnBatch = url.searchParams.has("batch");
  if (startedOnBatch || url.searchParams.has("page")) {
    url.searchParams.delete("batch");
    url.searchParams.delete("page");
    history.replaceState(null, "", url);
  }
  syncNavigation(filters());
  if (isMap) {
    if (!panel.hidden || filters().size) {
      if (filters().size) document.dispatchEvent(new CustomEvent("map:filter-pending", {
        detail: {label: filterLabel(), filtered: true}
      }));
      refresh(filters());
    }
    return;
  }
  syncResults();
  const first = readBatch(document);
  if (startedOnBatch) refresh(filters());
  else if (first.catalog.dataset.nextBatch) refresh(filters(), first);
})();
