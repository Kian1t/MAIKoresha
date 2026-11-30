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
  let pending;
  let timer;

  function syncResults() {
    const catalog = results.querySelector(".map-catalog");
    const filtered = catalog.dataset.filtered === "true";
    const links = [...catalog.querySelectorAll(".catalog-person")];
    const total = catalog.querySelector(".result-count").textContent;
    if (gridResults) {
      document.getElementById("directory-count").textContent = "Найдено участников: " + total;
    } else {
      const matches = filtered ? new Set(links.map(link => link.pathname)) : null;
      document.dispatchEvent(new CustomEvent("map:matches", {detail: matches}));
    }
    reset.hidden = !filtered;
    const count = form.querySelectorAll("[name=skill]:checked").length;
    document.getElementById("skill-count").textContent = count || "";
    if (!gridResults) status.textContent = filtered ? "Найдено участников: " + total : "";
  }

  function filters() {
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) {
      if (key !== "search" && value.trim()) params.append(key, value.trim());
    }
    return params;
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
    trigger.href = viewUrl(params, panel.hidden);
    trigger.dataset.filtered = String([...params.keys()].some(key => key !== "page"));
    close.href = viewUrl(params, false);
    for (const link of document.querySelectorAll(".people-pages a")) {
      const target = new URL(link.href);
      target.searchParams.set("search", panel.hidden ? "0" : "1");
      link.href = target;
    }
    if (push) history.pushState(null, "", url);
    else history.replaceState(null, "", url);
  }

  async function refresh(params) {
    const endpoint = new URL(form.dataset.resultsUrl, location.href);
    endpoint.search = params;
    const request = new AbortController();
    pending = request;
    results.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(endpoint, {signal: request.signal, headers: {"X-Requested-With": "XMLHttpRequest"}});
      if (!response.ok || response.redirected) throw new Error("Search unavailable");
      const html = await response.text();
      if (request.signal.aborted) return;
      const template = document.createElement("template");
      template.innerHTML = html;
      const catalog = template.content.querySelector(".map-catalog");
      const grid = template.content.querySelector(".people-grid");
      const pager = template.content.querySelector(".people-pages");
      const mapData = template.content.querySelector("#star-data");
      if (!catalog || !pager || (gridResults ? !grid : !mapData)) throw new Error("Missing results");
      catalog.open = true;
      results.replaceChildren(catalog);
      document.querySelector(".people-pages").replaceWith(pager);
      if (gridResults) {
        gridResults.replaceChildren(grid);
        grid.querySelectorAll("details.project-peek").forEach(enableProjectPeek);
      } else {
        document.getElementById("star-data").replaceWith(mapData);
        document.dispatchEvent(new Event("map:page"));
      }
      syncNavigation(params);
      syncResults();
    } catch (error) {
      if (!request.signal.aborted) location.assign(viewUrl(params, !panel.hidden));
    } finally {
      if (pending === request) results.removeAttribute("aria-busy");
    }
  }

  function schedule(delay = 0) {
    clearTimeout(timer);
    pending?.abort();
    const params = filters();
    syncNavigation(params);
    timer = setTimeout(() => refresh(params), delay);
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

  function toggleSearch(event) {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    panel.hidden = !panel.hidden;
    trigger.setAttribute("aria-expanded", String(!panel.hidden));
    const params = filters();
    const page = new URL(location.href).searchParams.get("page");
    if (page) params.set("page", page);
    syncNavigation(params, true);
    if (panel.hidden) {
      trigger.focus({preventScroll:true});
    } else {
      query.focus();
    }
  }
  trigger.addEventListener("click", toggleSearch);
  close.addEventListener("click", toggleSearch);
  panel.addEventListener("keydown", event => {
    if (event.key === "Escape") panel.querySelector(".search-close").click();
  });
  window.addEventListener("popstate", () => location.reload());
  syncResults();
})();
