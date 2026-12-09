// Both search and the workplace editor accept free text, including with JS disabled.
function setupCompanyPicker(picker) {
  const input = picker.querySelector("[data-company-input]");
  const list = picker.querySelector(".company-suggestions");
  list.id = input.id + "-options";
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", "Подсказки компаний");
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-controls", list.id);
  input.setAttribute("aria-autocomplete", "list");
  let request, timer, active;
  function close() {
    clearTimeout(timer);
    request?.abort();
    active = -1;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }
  function choose(name) {
    input.value = name;
    close();
    input.focus();
    input.dispatchEvent(new Event("change", {bubbles: true}));
  }
  async function suggest() {
    const url = new URL(picker.dataset.companies, location.href);
    url.searchParams.set("q", input.value);
    const controller = new AbortController();
    request = controller;
    try {
      const response = await fetch(url, {signal: controller.signal});
      if (!response.ok || response.redirected) return;
      const {companies} = await response.json();
      if (controller.signal.aborted) return;
      list.replaceChildren();
      for (const [i, company] of companies.entries()) {
        const option = document.createElement("button");
        option.type = "button";
        option.tabIndex = -1;
        option.id = list.id + "-" + i;
        option.setAttribute("role", "option");
        if (company.logo) {
          const img = document.createElement("img");
          img.className = "company-logo";
          img.src = company.logo;
          img.alt = "";
          option.append(img);
        }
        option.append(company.name);
        option.onpointerdown = event => event.preventDefault();
        option.onclick = () => choose(company.name);
        list.append(option);
      }
      list.hidden = !companies.length;
      input.setAttribute("aria-expanded", String(!list.hidden));
    } catch { /* Free text remains available when suggestions cannot load. */ }
  }
  function schedule() {
    close();
    if (input.form?.elements.work_flags && !input.value.trim()) return;
    timer = setTimeout(suggest, 140);
  }
  input.addEventListener("focus", schedule);
  input.addEventListener("input", schedule);
  input.addEventListener("blur", close);
  input.addEventListener("keydown", event => {
    if (list.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const count = list.children.length;
      active = event.key === "ArrowDown" ? (active + 1) % count : ((active < 0 ? 0 : active) - 1 + count) % count;
      const option = list.children[active];
      for (const item of list.children) item.setAttribute("aria-selected", String(item === option));
      input.setAttribute("aria-activedescendant", option.id);
      option.scrollIntoView({block: "nearest"});
    } else if (event.key === "Enter" && active >= 0) {
      event.preventDefault();
      list.children[active].click();
    }
  });
  close();
}

document.querySelectorAll("[data-companies]").forEach(setupCompanyPicker);

function updateJobOptions(form) {
  const {is_current, is_visible} = form.elements;
  for (const [selector, show] of [
    ["[data-end-month]", !is_current.checked],
    ["[data-primary-choice]", is_current.checked && is_visible.checked],
    ["[data-referral-choice]", is_current.checked],
  ]) {
    const row = form.querySelector(selector);
    row.hidden = !show;
    row.querySelector("input").disabled = !show;
  }
}
for (const form of document.querySelectorAll("form:has([name=work_flags])")) {
  form.addEventListener("change", event => {
    if (["is_current", "is_visible"].includes(event.target.name)) updateJobOptions(form);
  });
  updateJobOptions(form);
}
