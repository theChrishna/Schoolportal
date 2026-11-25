/*
 * "Match my computer" (apps/accounts/appearance.py): before the page is drawn, show it light or dark like the
 * computer, and follow the computer if it changes while the page is open. Light and Dark need no script.
 * Without scripts "Match my computer" shows light.
 */
(function () {
  "use strict";
  var root = document.documentElement;
  if (root.getAttribute("data-theme-choice") !== "system" || !window.matchMedia) { return; }
  var dark = window.matchMedia("(prefers-color-scheme: dark)");
  function apply() { root.setAttribute("data-theme", dark.matches ? "dark" : "light"); }
  apply();
  if (dark.addEventListener) { dark.addEventListener("change", apply); } else if (dark.addListener) { dark.addListener(apply); }
})();
