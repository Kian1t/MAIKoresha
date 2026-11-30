(() => {
  const bell = document.getElementById("notification-bell");
  if (!bell) return;
  const trigger = bell.querySelector("summary");
  const badge = trigger.querySelector(".notification-badge");
  const panel = document.getElementById("team-feed");
  let reading = false;
  let refresh;

  function showCount(value) {
    badge.querySelector("[data-count]").textContent = value;
    badge.hidden = value === "0";
  }

  async function markRead() {
    refresh?.abort();
    const form = panel.querySelector("form");
    if (!form || reading) return;
    reading = true;
    try {
      const response = await fetch(form.action, {
        method: "POST", body: new FormData(form), headers: {"X-Requested-With": "XMLHttpRequest"},
      });
      if (response.status === 204) {
        form.remove();
        showCount("0");
      }
    } catch {
      // Keep the badge until the server confirms the acknowledgement.
    } finally {
      reading = false;
    }
  }

  async function refreshNotices(opened = false) {
    if (document.hidden || (bell.open && opened !== true) || reading) return;
    if (opened === true) refresh?.abort();
    else if (refresh) return;
    const controller = new AbortController();
    refresh = controller;
    try {
      const response = await fetch(bell.dataset.url, {signal: controller.signal});
      if (response.redirected || response.status === 403) {
        bell.open = false;
        bell.hidden = true;
        return;
      }
      if (!response.ok) return;
      const fragment = document.createElement("template");
      fragment.innerHTML = await response.text();
      const list = fragment.content.querySelector(".notification-list");
      if (!list || controller.signal.aborted || (bell.open && opened !== true)) return;
      panel.querySelector(".notification-list").replaceWith(list);
      list.querySelectorAll("details.project-peek").forEach(enableProjectPeek);
      showCount(list.dataset.unread);
    } catch {
      // The current list remains usable when offline.
    } finally {
      if (refresh === controller) refresh = null;
    }
  }

  bell.addEventListener("toggle", async () => {
    if (!bell.open) return;
    if (panel.querySelector("[data-deferred]")) await refreshNotices(true);
    if (bell.open) markRead();
  });
  bell.addEventListener("keydown", event => {
    if (event.key === "Escape" && bell.open) {
      bell.open = false;
      trigger.focus();
    }
  });
  bell.addEventListener("focusout", event => {
    if (event.relatedTarget && !bell.contains(event.relatedTarget)) bell.open = false;
  });
  document.addEventListener("pointerdown", event => {
    if (bell.open && !bell.contains(event.target)) bell.open = false;
  });
  window.setInterval(refreshNotices, 60000);
  window.addEventListener("pageshow", event => { if (event.persisted) refreshNotices(); });
  document.addEventListener("visibilitychange", refreshNotices);
})();
