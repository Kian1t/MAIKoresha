(() => {
  const team = document.getElementById("project-team");
  const link = team.querySelector("a");
  team.addEventListener("toggle", async () => {
    if (!team.open || !link.isConnected || team.hasAttribute("aria-busy")) return;
    team.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(link.href, {headers: {"X-Requested-With": "XMLHttpRequest"}});
      if (!response.ok || response.redirected) return;
      const fragment = document.createElement("template");
      fragment.innerHTML = await response.text();
      const form = fragment.content.querySelector("form");
      if (form) link.replaceWith(form);
    } catch {
      // The link opens the server-rendered form if a fragment cannot be loaded.
    } finally {
      team.removeAttribute("aria-busy");
    }
  });
})();
