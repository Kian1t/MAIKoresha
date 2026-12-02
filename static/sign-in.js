const form = document.getElementById("sign-in");
const email = form.elements.email;
const password = form.elements.password;
const passwordField = document.getElementById("password-field");
const passwordTools = document.getElementById("password-tools");
const submit = document.getElementById("login-submit");

function updateLogin() {
  const address = email.value.trim().toLowerCase();
  const domain = address.slice(address.lastIndexOf("@") + 1);
  const valid = address.includes("@") && email.validity.valid;
  const institutional = valid && domain === form.dataset.domain;
  const personal = valid && !institutional && (domain.includes(".") || domain === "localhost");
  if (!personal && (!passwordField.hidden || institutional)) password.value = "";
  passwordField.hidden = passwordTools.hidden = !personal;
  password.disabled = institutional;
  password.required = personal;
  submit.textContent = institutional ? "Получить код" : "Войти";
}

email.addEventListener("input", updateLogin);
email.addEventListener("change", updateLogin);
form.addEventListener("focusin", updateLogin);
form.addEventListener("animationstart", updateLogin);
window.addEventListener("pageshow", updateLogin);
updateLogin();
