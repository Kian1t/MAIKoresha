(() => {
  const trigger = document.getElementById("club-search");
  const dialog = document.getElementById("settings-search");
  const query = document.getElementById("settings-query");
  const empty = document.getElementById("settings-search-empty");
  const entries = Array.from(document.querySelectorAll("#settings-results li"));
  const normalize = value => value.toLocaleLowerCase("ru").replaceAll("ё", "е");

  function filter() {
    const words = normalize(query.value.trim()).split(/\s+/);
    for (const entry of entries) {
      const text = normalize(entry.textContent + " " + entry.dataset.keywords);
      entry.hidden = !words.every(word => text.includes(word));
    }
    empty.hidden = entries.some(entry => !entry.hidden);
  }

  trigger.addEventListener("click", () => {
    query.value = "";
    filter();
    dialog.showModal();
  });
  query.addEventListener("input", filter);
  query.addEventListener("keydown", event => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      entries.find(entry => !entry.hidden)?.querySelector("a").click();
    }
  });
  dialog.addEventListener("click", event => {
    if (event.target.closest("#settings-results a")) dialog.close();
  });
})();
