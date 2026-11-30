(() => {
  const form = document.getElementById("project-filters");
  const panel = document.getElementById("project-search");
  const results = document.getElementById("project-results");
  const reset = document.getElementById("project-search-reset");
  const count = document.getElementById("project-count");
  const scopeLinks = document.querySelectorAll("[data-project-scope]");
  let pending;
  let timer;

  async function refresh(url, controller) {
    try {
      const response = await fetch(url, {
        headers: {"X-Requested-With": "XMLHttpRequest"}, signal: controller.signal,
      });
      if (!response.ok || response.redirected) throw new Error("Search unavailable");
      const template = document.createElement("template");
      template.innerHTML = await response.text();
      if (controller.signal.aborted) return;
      const grid = template.content.querySelector(".project-grid[data-result-count]");
      if (!grid) throw new Error("Missing project results");
      results.replaceChildren(grid);
      count.textContent = "Найдено проектов: " + grid.dataset.resultCount;
      history.replaceState(null, "", url);
    } catch {
      if (!controller.signal.aborted) location.assign(url);
    } finally {
      if (controller === pending) results.removeAttribute("aria-busy");
    }
  }

  function schedule(delay) {
    clearTimeout(timer);
    pending?.abort();
    const controller = new AbortController();
    pending = controller;
    const url = new URL(form.action);
    for (const [name, value] of new FormData(form)) {
      if (value.trim()) url.searchParams.append(name, value.trim());
    }
    reset.hidden = !["q", "skill", "recruiting"].some(key => url.searchParams.has(key));
    for (const link of scopeLinks) link.search = url.search;
    results.setAttribute("aria-busy", "true");
    timer = setTimeout(() => refresh(url, controller), delay);
  }

  form.elements.q.addEventListener("input", () => schedule(160));
  form.addEventListener("change", event => {
    if (event.target.type === "checkbox") schedule(0);
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    schedule(0);
  });
  panel.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      panel.querySelector(".search-dismiss").click();
    }
  });
})();
