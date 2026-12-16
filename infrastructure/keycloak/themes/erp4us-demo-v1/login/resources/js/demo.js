// "Sign in as demo": fill in the public demo account and submit the normal login form.
document.addEventListener("click", function (event) {
  var button = event.target.closest && event.target.closest("#erp4us-demo-login");
  var form = document.getElementById("kc-form-login");
  if (!button || !form) return;
  form.elements.username.value = button.dataset.username;
  form.elements.password.value = button.dataset.password;
  var login = document.getElementById("kc-login");
  if (form.requestSubmit) form.requestSubmit(login); else form.submit();
});
