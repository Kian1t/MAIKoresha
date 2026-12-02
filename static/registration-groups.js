const courseSelect = document.querySelector("#id_course");
const groupSelect = document.querySelector("#id_group");
const groupsByCourse = JSON.parse(document.querySelector("#registration-groups").textContent);

function updateGroups(selected = "") {
  const codes = groupsByCourse[courseSelect.value] || [];
  groupSelect.replaceChildren(new Option("Выберите группу", ""));
  for (const code of codes) groupSelect.add(new Option(code, code));
  groupSelect.value = codes.includes(selected) ? selected : "";
  groupSelect.disabled = !courseSelect.value;
}

updateGroups(groupSelect.value);
courseSelect.addEventListener("change", () => updateGroups());
