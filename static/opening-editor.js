(() => {
  const button = document.getElementById("add-opening");
  const rows = document.getElementById("opening-rows");
  const template = document.getElementById("opening-template");
  const total = document.getElementById("id_openings-TOTAL_FORMS");
  button.hidden = false;
  button.addEventListener("click", () => {
    const row = template.content.cloneNode(true);
    for (const el of row.querySelectorAll("[id],[for],[name]")) {
      for (const attr of ["id", "for", "name"]) {
        if (el.hasAttribute(attr)) el.setAttribute(attr, el.getAttribute(attr).replaceAll("__prefix__", total.value));
      }
    }
    const input = row.querySelector('input[type="text"]');
    rows.append(row);
    total.value = String(Number(total.value) + 1);
    input.focus();
  });
})();
