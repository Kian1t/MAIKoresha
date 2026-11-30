(() => {
  const choices = document.querySelectorAll('input[name="card-size"]');
  const key = "mai.people.cardSize";
  for (const choice of choices) {
    try {
      if (localStorage.getItem(key) === choice.value) choice.checked = true;
    } catch { /* The controls also work without storage. */ }
    choice.addEventListener("change", () => {
      try { localStorage.setItem(key, choice.value); } catch { /* Use the size for this visit. */ }
    });
  }
})();
