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
  const draftKey = profile.dataset.draftKey;
  const draftStatus = document.getElementById("profile-draft-status");
  const read = field => field.type === "checkbox" ? field.checked : field.value;
  const fields = Array.from(profile.elements)
    .filter(field => field.name && !field.disabled && field.matches('input:not([type=hidden], [type=file]), select, textarea'))
    .map(field => ({
      field,
      key: JSON.stringify([field.name, field.type === "checkbox" ? field.value : null]),
      initial: read(field),
    }));

  function rememberDraft() {
    const changes = fields.filter(({field, initial}) => read(field) !== initial)
      .map(({field, key, initial}) => [key, [initial, read(field)]]);
    try {
      if (changes.length) sessionStorage.setItem(draftKey, JSON.stringify(changes));
      else sessionStorage.removeItem(draftKey);
      draftStatus.textContent = changes.length ? "Черновик сохранён в этой вкладке. Чтобы обновить профиль, нажмите «Сохранить»." : "";
    } catch {
      draftStatus.textContent = changes.length ? "Чтобы сохранить правки, нажмите «Сохранить»." : "";
    }
  }

  try {
    const draft = new Map(JSON.parse(sessionStorage.getItem(draftKey) || "[]"));
    for (const {field, key, initial} of fields) {
      const change = draft.get(key);
      // Keep newer server values, including values imported from a linked account.
      if (!change || change[0] !== initial) continue;
      if (field.type === "checkbox") field.checked = change[1];
      else field.value = change[1];
    }
    if (draft.size) rememberDraft();
  } catch {
    // The form still works when browser storage is disabled.
  }
  document.addEventListener("input", event => {
    if (event.target.form === profile) rememberDraft();
  });
  function discardDraft() {
    try { sessionStorage.removeItem(draftKey); } catch { /* Storage is optional. */ }
  }
  profile.addEventListener("submit", discardDraft);
  document.getElementById("cancel-profile-edit").addEventListener("click", discardDraft);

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
