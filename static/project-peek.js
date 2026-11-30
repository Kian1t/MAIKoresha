// A tap or keyboard activation pins the native disclosure; a hover is temporary.
function enableProjectPeek(peek) {
  const trigger = peek.closest(".person-card") || peek;
  const summary = peek.querySelector("summary");
  let hoverOpened = false;
  let timer;
  trigger.addEventListener("pointerenter", event => {
    clearTimeout(timer);
    if (event.pointerType !== "mouse" || peek.open) return;
    timer = setTimeout(() => { hoverOpened = true; peek.open = true; }, 180);
  });
  trigger.addEventListener("pointerleave", () => {
    clearTimeout(timer);
    if (hoverOpened && !peek.contains(document.activeElement)) {
      peek.open = false;
      hoverOpened = false;
    }
  });
  summary.addEventListener("click", event => {
    clearTimeout(timer);
    if (hoverOpened) event.preventDefault();
    hoverOpened = false;
  });
  peek.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      peek.open = false;
      hoverOpened = false;
      summary.focus();
    }
  });
}
document.querySelectorAll("details.project-peek").forEach(enableProjectPeek);
