function createStarCard(stage, selectProject) {
  const card = document.getElementById("star-card");
  const link = card.querySelector(".card-profile");
  const projects = card.querySelector(".card-projects");
  const relations = card.querySelector(".card-relations");
  const cache = new Map();
  let selected, pinned, timer;

  function close(focus = false) {
    clearTimeout(timer);
    if (!selected) return;
    selected.el.setAttribute("aria-expanded", "false");
    if (focus) selected.el.focus({preventScroll: true});
    selected = null;
    pinned = false;
    card.hidden = true;
  }
  function place() {
    if (!selected) return;
    const {sx, sy} = selected, gap = 18;
    const w = stage.clientWidth, h = stage.clientHeight;
    const x = sx + gap + card.offsetWidth < w ? sx + gap : sx - gap - card.offsetWidth;
    card.style.left = Math.max(8, Math.min(w - card.offsetWidth - 8, x)) + "px";
    card.style.top = Math.max(8, Math.min(h - card.offsetHeight - 8, sy - card.offsetHeight / 2)) + "px";
  }
  function action(text, click) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "text-link";
    button.textContent = text;
    button.onclick = click;
    return button;
  }
  async function details(item) {
    const {id} = item.person;
    try {
      if (!cache.has(id)) cache.set(id, fetch(stage.dataset.card.replace(/0\/$/, id + "/")).then(response => {
        if (!response.ok || response.redirected) throw Error();
        return response.json();
      }));
      const data = await cache.get(id);
      if (selected !== item) return;
      projects.innerHTML = data.html;
      card.querySelector(".team-badge").hidden = !data.projects.length;
      for (const project of data.shared || []) {
        relations.append(action("Общий проект · " + project.title, () => selectProject(String(project.id))));
      }
      for (const person of data.coauthors || []) {
        const a = document.createElement("a");
        a.className = "text-link";
        a.href = item.person.url.replace(/\d+\/$/, person.id + "/");
        a.textContent = "Общий соавтор · " + person.name;
        relations.append(a);
      }
    } catch {
      cache.delete(id);
      if (selected === item) projects.replaceChildren(action("Загрузить проекты и связи", () => details(item)));
    }
    place();
  }
  function open(item, pin) {
    clearTimeout(timer);
    if (!pin && pinned) return;
    if (selected === item) {
      if (pinned && pin) close(true);
      else if (pin) { pinned = true; link.focus({preventScroll: true}); }
      return;
    }
    close();
    selected = item;
    pinned = pin;
    item.el.setAttribute("aria-expanded", "true");
    const p = item.person;
    card.querySelector("h2").textContent = p.name;
    card.querySelector(".card-group").textContent = p.region.startsWith("alumni:") ?
      ["Выпускники", p.region.split(":")[1] || "Год выпуска не указан", p.group].filter(Boolean).join(" · ") :
      p.group || "Группа не указана";
    card.querySelector(".card-skills").replaceChildren(...p.skills.map(skill => {
      const tag = document.createElement("span"); tag.textContent = skill; return tag;
    }));
    card.querySelector(".team-badge").hidden = true;
    projects.replaceChildren();
    relations.replaceChildren();
    link.href = p.url;
    card.hidden = false;
    card.scrollTop = 0;
    place();
    details(item);
    if (pin) link.focus({preventScroll: true});
  }
  function leave() {
    if (!pinned) timer = setTimeout(() => { if (!card.contains(document.activeElement)) close(); }, 230);
  }
  card.querySelector(".card-close").onclick = () => close(true);
  card.onpointerenter = () => clearTimeout(timer);
  card.onpointerleave = leave;
  card.onclick = event => {
    const choice = event.target.closest("[data-project]");
    if (choice) selectProject(choice.dataset.project);
  };
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && selected) { event.preventDefault(); close(true); }
  });
  document.addEventListener("pointerdown", event => {
    if (!card.contains(event.target) && !event.target.closest(".map-star")) close();
  });
  return {open, close, leave, place};
}
