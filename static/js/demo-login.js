document.addEventListener("click", function (event) {
  var btn = event.target.closest("[data-demo-email]");
  if (!btn) return;
  var form = btn.closest("section").querySelector("form");
  if (!form) return;
  var userInput = form.querySelector('input[name="username"]');
  var passInput = form.querySelector('input[name="password"]');
  if (userInput && passInput) {
    userInput.value = btn.getAttribute("data-demo-email");
    passInput.value = btn.getAttribute("data-demo-pass") || "";
    form.submit();
  }
});
