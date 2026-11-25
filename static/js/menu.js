/*
 * The Menu button (screens narrower than 1100px): opens and closes the sidebar (templates/base.html).
 * Without scripts the sidebar is simply shown above the page, so nothing is ever out of reach.
 * Escape closes it and puts the focus back on the button. Nothing slides or moves on its own.
 */
document.documentElement.classList.add("js");
document.addEventListener("DOMContentLoaded", function () {
  var button = document.querySelector(".menu-button");
  var menu = document.getElementById("sidebar");
  if (!button || !menu) { return; }
  button.hidden = false;
  function setOpen(open) {
    menu.classList.toggle("is-open", open);
    button.setAttribute("aria-expanded", open ? "true" : "false");
  }
  button.addEventListener("click", function () {
    var open = button.getAttribute("aria-expanded") !== "true";
    setOpen(open);
    if (open) {
      var first = menu.querySelector("nav a");
      if (first) { first.focus(); }
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && button.getAttribute("aria-expanded") === "true") {
      setOpen(false);
      button.focus();
    }
  });
});

/*
 * The narrow menu (a person's choice, User.narrow_menu; wide screens only). A strip of icons that opens OVER the
 * page so nothing below moves:
 *   - the pointer rests on it for 0.15 s, or the keyboard reaches it (Tab), or "Show the menu" is pressed;
 * and closes:
 *   - 0.3 s after the pointer leaves (unless the keyboard is still inside it), when the keyboard leaves it,
 *     on Escape, on "Show the menu" again, or on a click elsewhere on the page.
 * Without scripts the full menu shows (site.css applies the strip only with the "js" class).
 */
document.addEventListener("DOMContentLoaded", function () {
  var menu = document.getElementById("sidebar");
  var toggle = menu && menu.querySelector(".rail-toggle");
  if (!toggle || !menu.closest(".menu-narrow")) { return; }
  var wide = window.matchMedia("(min-width: 1101px)");
  var still = window.matchMedia("(prefers-reduced-motion: reduce)");
  var openTimer = null, closeTimer = null, pointerInside = false, quiet = false;
  toggle.hidden = false;

  function isOpen() { return menu.classList.contains("is-expanded"); }
  function keyboardInside() { return !!menu.querySelector(":focus-visible"); }
  function stopTimers() { clearTimeout(openTimer); clearTimeout(closeTimer); }
  function setOpen(open) {
    stopTimers();
    if (open && !wide.matches) { return; }
    if (open) { document.dispatchEvent(new CustomEvent("menus:open", { detail: "rail" })); }
    menu.classList.toggle("is-expanded", open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    // The words may wrap only once the menu is fully open (at once if motion is reduced).
    menu.classList.toggle("is-settled", open && still.matches);
  }
  menu.addEventListener("transitionend", function (event) {
    if (event.target === menu && event.propertyName === "width" && isOpen()) { menu.classList.add("is-settled"); }
  });

  menu.addEventListener("pointerenter", function (event) {
    if (event.pointerType !== "mouse") { return; }
    pointerInside = true;
    clearTimeout(closeTimer);
    if (!isOpen() && !quiet) { openTimer = setTimeout(function () { setOpen(true); }, 150); }
  });
  menu.addEventListener("pointerleave", function (event) {
    if (event.pointerType !== "mouse") { return; }
    pointerInside = false;
    quiet = false;
    clearTimeout(openTimer);
    if (isOpen()) { closeTimer = setTimeout(function () { if (!keyboardInside()) { setOpen(false); } }, 300); }
  });
  menu.addEventListener("focusin", function () {
    if (quiet) { return; }
    if (keyboardInside()) { setOpen(true); }
  });
  menu.addEventListener("focusout", function () {
    setTimeout(function () {
      if (!menu.contains(document.activeElement) && !pointerInside) { setOpen(false); }
    }, 0);
  });
  toggle.addEventListener("click", function () { setOpen(!isOpen()); });
  document.addEventListener("pointerdown", function (event) {
    if (isOpen() && !menu.contains(event.target)) { setOpen(false); }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape" || !isOpen()) { return; }
    var hadFocus = menu.contains(document.activeElement);
    quiet = true;  // stay closed until the pointer leaves or the next Tab
    setOpen(false);
    if (hadFocus) { toggle.focus(); }
    setTimeout(function () { quiet = pointerInside; }, 0);
  });
  wide.addEventListener("change", function () { if (!wide.matches) { setOpen(false); } });
  document.addEventListener("menus:open", function (event) { if (event.detail !== "rail" && isOpen()) { setOpen(false); } });
});

/*
 * The profile menu (top right). A click opens a panel under the top bar; it closes on Escape (focus goes back to the
 * button), on a click elsewhere, and when the keyboard moves out of it. Opening it closes the narrow sidebar, and the
 * reverse. It is a plain disclosure: Tab goes through the items. Without scripts the button is a link to "My account".
 */
document.addEventListener("DOMContentLoaded", function () {
  var button = document.querySelector(".profile-button");
  var panel = document.getElementById("profile-panel");
  if (!button || !panel) { return; }
  button.hidden = false;
  function isOpen() { return !panel.hidden; }
  function setOpen(open) {
    if (open) { document.dispatchEvent(new CustomEvent("menus:open", { detail: "profile" })); }
    panel.hidden = !open;
    button.setAttribute("aria-expanded", open ? "true" : "false");
  }
  button.addEventListener("click", function () { setOpen(!isOpen()); });
  document.addEventListener("pointerdown", function (event) {
    if (isOpen() && !panel.contains(event.target) && !button.contains(event.target)) { setOpen(false); }
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && isOpen()) { setOpen(false); button.focus(); }
  });
  document.addEventListener("focusin", function (event) {
    if (isOpen() && !panel.contains(event.target) && !button.contains(event.target)) { setOpen(false); }
  });
  document.addEventListener("menus:open", function (event) { if (event.detail !== "profile" && isOpen()) { setOpen(false); } });
});
