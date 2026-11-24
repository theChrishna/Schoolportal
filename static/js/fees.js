/*
 * The fee part of a new admission (templates/fees/_admission_fees.html): one agreed total for the year.
 * - "Same as the fee structure" ticked: the total box shows the standard total and cannot be typed in.
 *   Unticked: the box opens for typing. A typed total equal to the standard ticks the box again (when the person
 *   leaves the box, so a longer number can still be typed).
 * - As the total is typed, the difference and the reason box follow; "Advanced" shows the amounts by kind of fee and
 *   what is still to share.
 * Only a help: without it every box can be typed in, and the check page and the server work it all out again.
 */
(function () {
  "use strict";

  function money(n) {
    return "₹" + Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function amount(input) {
    var raw = (input.value || "").replace(/[,₹\s]/g, "");
    if (raw === "" || isNaN(parseFloat(raw))) { return null; }
    return Math.round(parseFloat(raw) * 100) / 100;
  }
  function parts(box) {
    return {
      same: box.querySelector("input[name='same']"),
      total: box.querySelector("[data-total]"),
      advanced: box.querySelector("input[name='advanced']"),
      byKind: box.querySelectorAll("[data-by-kind]"),
      byKindBox: box.querySelector("#by-kind"),
      reason: box.querySelector("#agreed-reason")
    };
  }
  function shareOut(total, inputs) {
    // Whole rupees in proportion to the fee structure, the remainder on the last: as the portal would split it.
    var weights = Array.prototype.map.call(inputs, function (i) { return parseFloat(i.getAttribute("data-standard")); });
    var whole = weights.reduce(function (a, b) { return a + b; }, 0), given = 0;
    Array.prototype.forEach.call(inputs, function (input, n) {
      var part = n < inputs.length - 1 ? (whole ? Math.round(total * weights[n] / whole) : 0) : total - given;
      given += part;
      input.value = part.toFixed(2);
    });
  }
  function update(box) {
    var p = parts(box);
    if (!p.total) { return; }
    var standard = parseFloat(p.total.getAttribute("data-standard"));
    if (p.same) {
      p.total.readOnly = p.same.checked;
      if (p.same.checked) { p.total.value = standard.toFixed(2); }
    }
    var total = amount(p.total), diff = total === null ? 0 : Math.round((total - standard) * 100) / 100;
    var line = document.getElementById("total-diff");
    if (line) {
      line.textContent = total === null ? "" : !diff ? box.getAttribute("data-same")
        : box.getAttribute(diff < 0 ? "data-less" : "data-more").replace("%(amount)s", money(diff));
    }
    var advanced = p.advanced && p.advanced.checked && !(p.same && p.same.checked);
    if (p.byKindBox) { p.byKindBox.hidden = !advanced && !p.byKindBox.querySelector(".field-error"); }
    if (advanced) {
      var sum = 0;
      Array.prototype.forEach.call(p.byKind, function (input) { sum += amount(input) || 0; });
      var left = Math.round(((total || 0) - sum) * 100) / 100, leftLine = document.getElementById("by-kind-left");
      if (leftLine) {
        leftLine.textContent = !left ? box.getAttribute("data-shared")
          : box.getAttribute(left > 0 ? "data-left" : "data-over").replace("%(amount)s", money(left));
      }
    }
    // The reason is asked only when the total differs, or while it holds an error message.
    if (p.reason) { p.reason.hidden = (!diff || (p.same && p.same.checked)) && !p.reason.querySelector(".field-error"); }
  }
  function boxOf(el) { return el.closest && el.closest("#admission-fees"); }

  document.addEventListener("input", function (e) {
    var box = boxOf(e.target);
    if (box && (e.target.hasAttribute("data-total") || e.target.hasAttribute("data-by-kind"))) { update(box); }
  });
  document.addEventListener("change", function (e) {
    var box = boxOf(e.target);
    if (!box) { return; }
    var p = parts(box);
    if (e.target === p.same) {
      update(box);
      if (!p.same.checked) { p.total.focus(); p.total.select(); }
    } else if (e.target === p.total && p.same) {
      // A typed total equal to the fee structure ticks the box again (not while split by hand).
      var standard = parseFloat(p.total.getAttribute("data-standard"));
      if (amount(p.total) === standard && !(p.advanced && p.advanced.checked)) { p.same.checked = true; }
      update(box);
    } else if (e.target === p.advanced) {
      if (p.advanced.checked && p.same) { p.same.checked = false; }
      if (p.advanced.checked) { shareOut(amount(p.total) || 0, p.byKind); }
      update(box);
    }
  });
  function init() {
    var box = document.getElementById("admission-fees");
    if (box) { update(box); }
  }
  document.addEventListener("DOMContentLoaded", init);
  document.addEventListener("htmx:afterSwap", init);
})();
