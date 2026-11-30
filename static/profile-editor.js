(() => {
  const avatar = document.getElementById("avatar");
  avatar.addEventListener("change", event => {
    if (event.target.name === "photo" && event.target.files.length) {
      avatar.elements.avatar_source.value = "upload";
    } else if (event.target.name === "avatar_source" && event.target.value !== "upload") {
      avatar.elements.photo.value = "";
    }
  });
  const profile = document.getElementById("editor-form");
  const initial = new URLSearchParams(new FormData(profile)).toString();
  const protectEdits = event => {
    event.preventDefault();
    event.returnValue = "";
  };
  document.addEventListener("input", event => {
    if (event.target.form !== profile) return;
    if (new URLSearchParams(new FormData(profile)).toString() === initial) {
      window.removeEventListener("beforeunload", protectEdits);
    } else {
      window.addEventListener("beforeunload", protectEdits);
    }
  });
  profile.addEventListener("submit", () => window.removeEventListener("beforeunload", protectEdits));

  const feedback = document.getElementById("visibility-feedback");
  for (const form of document.querySelectorAll("#connections .visibility-form")) {
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const toggle = form.querySelector("button");
      const data = new FormData(form);
      data.set(toggle.name, toggle.value);
      toggle.disabled = true;
      feedback.textContent = "";
      try {
        const response = await fetch(form.action, {
          method: "POST", body: data, headers: {"X-Requested-With": "XMLHttpRequest"},
        });
        if (!response.ok) throw new Error();
        const {visible} = await response.json();
        toggle.setAttribute("aria-checked", String(visible));
        toggle.value = visible ? "0" : "1";
      } catch {
        feedback.textContent = "Не удалось сохранить видимость ссылки. Попробуйте ещё раз.";
      } finally {
        toggle.disabled = false;
      }
    });
  }
})();
