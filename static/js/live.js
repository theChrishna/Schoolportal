/* Live search helpers (used with HTMX). Plain JavaScript, no other library.
 * - If a live update fails, show a plain message: the Search button still works without it.
 * - After the address changes, the language switch returns to the same results.
 */
(function () {
  "use strict";
  function errorBox() { return document.getElementById("live-error"); }
  function show(on) { var box = errorBox(); if (box) { box.hidden = !on; } }
  document.addEventListener("htmx:responseError", function () { show(true); });
  document.addEventListener("htmx:sendError", function () { show(true); });
  document.addEventListener("htmx:afterSwap", function () { show(false); });
  document.addEventListener("htmx:pushedIntoHistory", function () {
    var next = document.querySelector(".language-switch input[name=next]");
    if (next) { next.value = window.location.pathname + window.location.search; }
  });
})();
