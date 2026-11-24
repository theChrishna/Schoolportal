/*
 * The agreed fee table of a new admission (templates/fees/_admission_fees.html): as an agreed amount is typed, the
 * difference, the total and the reason box follow. Only a help: the check page and the server work it all out again.
 */
(function () {
  "use strict";

  function money(n) {
    return "₹" + Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function words(box, d) {
    if (!d) { return "—"; }
    return (d < 0 ? box.getAttribute("data-less") : box.getAttribute("data-more")).replace("%(amount)s", money(d));
  }
  function value(input) {
    var s = parseFloat(input.getAttribute("data-standard")), raw = input.value.replace(/[,₹\s]/g, "");
    var v = raw === "" ? s : parseFloat(raw);
    return isNaN(v) || v < 0 ? s : v;
  }
  function update(box) {
    var inputs = box.querySelectorAll("[data-agreed]"), std = 0, agreed = 0, any = false;
    Array.prototype.forEach.call(inputs, function (input) {
      var s = parseFloat(input.getAttribute("data-standard")), v = value(input), d = Math.round((v - s) * 100) / 100;
      std += s; agreed += v; any = any || d !== 0;
      var cell = document.getElementById("diff-" + input.getAttribute("data-agreed"));
      if (cell) { cell.textContent = words(box, d); }
    });
    if (!inputs.length) { return; }
    var total = document.getElementById("total-agreed"), diff = document.getElementById("total-diff");
    if (total) { total.textContent = money(agreed); }
    if (diff) { diff.textContent = words(box, Math.round((agreed - std) * 100) / 100); }
    var reason = document.getElementById("agreed-reason");
    // Shown while it is needed, or while it holds an error message.
    if (reason) { reason.hidden = !any && !reason.querySelector(".field-error"); }
  }
  function init() {
    var box = document.getElementById("admission-fees");
    if (box) { update(box); }
  }
  document.addEventListener("input", function (e) {
    if (e.target.hasAttribute && e.target.hasAttribute("data-agreed")) { update(e.target.closest("#admission-fees")); }
  });
  document.addEventListener("DOMContentLoaded", init);
  document.addEventListener("htmx:afterSwap", init);
})();
