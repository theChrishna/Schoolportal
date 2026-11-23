/* Live search, live filters and suggestions. Plain JavaScript with HTMX (self-hosted); see apps/core/live.py.
 *
 * Live lists (form[data-live], from templates/_live_form.html):
 * - Typing sends after a pause of 0.3 seconds. A dropdown, tick box or tab sends straight away, or after
 *   data-live-wait milliseconds (dashboards: several quick changes run the figures once).
 * - A date or amount box (data-live-value="date" / "amount") sends only when the value is complete and valid.
 * - Nothing is sent when nothing changed. Older requests are cancelled (hx-sync="this:replace").
 * - Only the results below the form change, so the typed text, the cursor and the focus never move.
 * - Tabs (a[data-live-tab]) set a hidden field of the form instead of loading a new page.
 * - A box with data-keep-scroll and an id keeps its sideways scroll position when the results change.
 * Single-dropdown pages (select[data-auto-submit]) reload the whole page when the choice changes.
 * Suggestions (input[data-suggest]) only suggest: a click, or Enter on a highlighted suggestion, picks one.
 * Enter with nothing highlighted sends the form exactly as before.
 * If a live update fails, a plain message shows: the Search button and the page still work without JavaScript.
 */
(function () {
  "use strict";
  var TYPING_PAUSE = 300;

  // --- Error line and language switch -------------------------------------------------------------
  function errorBox() { return document.getElementById("live-error"); }
  function showError(on) { var box = errorBox(); if (box) { box.hidden = !on; } }
  document.addEventListener("htmx:responseError", function () { showError(true); });
  document.addEventListener("htmx:sendError", function () { showError(true); });
  document.addEventListener("htmx:pushedIntoHistory", function () {
    var next = document.querySelector(".language-switch input[name=next]");
    if (next) { next.value = window.location.pathname + window.location.search; }
  });

  // --- Live lists ---------------------------------------------------------------------------------
  var timers = new WeakMap();
  var sent = new WeakMap();

  function liveForm(el) { return el && el.closest ? el.closest("form[data-live]") : null; }
  function state(form) { return new URLSearchParams(new FormData(form)).toString(); }

  function dateOk(value) {
    var d, m, y, parts = /^(\d{1,2})[-\/.](\d{1,2})[-\/.](\d{4})$/.exec(value);
    if (parts) { d = +parts[1]; m = +parts[2]; y = +parts[3]; } else {
      parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
      if (!parts) { return false; }
      y = +parts[1]; m = +parts[2]; d = +parts[3];
    }
    var day = new Date(y, m - 1, d);
    return y >= 1900 && day.getFullYear() === y && day.getMonth() === m - 1 && day.getDate() === d;
  }
  function amountOk(value) { return /^\d{1,10}(\.\d{1,2})?$/.test(value.replace(/,/g, "")); }
  function complete(input) {
    var kind = input.getAttribute("data-live-value"), value = input.value.trim();
    if (kind === "date") { return dateOk(value); }
    if (kind === "amount") { return amountOk(value); }
    return true;
  }
  // A half-typed date or amount anywhere in the form stops the form from being sent (an empty box is fine).
  function formComplete(form) {
    return Array.prototype.every.call(form.querySelectorAll("[data-live-value]"), function (input) {
      return input.value.trim() === "" || complete(input);
    });
  }

  function send(form) {
    clearTimeout(timers.get(form));
    if (!window.htmx || !formComplete(form)) { return; }
    var now = state(form);
    if (sent.get(form) === now) { return; }
    sent.set(form, now);
    window.htmx.trigger(form, "live");
  }
  function sendLater(form, ms) {
    clearTimeout(timers.get(form));
    timers.set(form, setTimeout(function () { send(form); }, ms));
  }
  function isChoice(el) { return el.tagName === "SELECT" || el.type === "checkbox" || el.type === "radio"; }

  document.querySelectorAll("form[data-live]").forEach(function (form) { sent.set(form, state(form)); });

  document.addEventListener("input", function (e) {
    var t = e.target, form = liveForm(t);
    if (!form || e.isComposing || isChoice(t) || t.hasAttribute("data-suggest")) { return; }
    if (!complete(t)) { clearTimeout(timers.get(form)); return; }
    sendLater(form, TYPING_PAUSE);
  });

  document.addEventListener("change", function (e) {
    var t = e.target, form = liveForm(t);
    if (form && isChoice(t)) {
      var wait = parseInt(form.getAttribute("data-live-wait") || "0", 10);
      if (wait > 0) { sendLater(form, wait); } else { send(form); }
    } else if (t.matches && t.matches("select[data-auto-submit]") && t.form) {
      if (t.form.requestSubmit) { t.form.requestSubmit(); } else { t.form.submit(); }
    }
  });

  // Search button or Enter: always sent (HTMX sends it); remember it so the same search is not sent twice.
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (form.matches && form.matches("form[data-live]")) { clearTimeout(timers.get(form)); sent.set(form, state(form)); }
  }, true);

  // Tabs that belong to a live list: change the hidden field, mark the tab, refresh the results.
  document.addEventListener("click", function (e) {
    var tab = e.target.closest ? e.target.closest("a[data-live-tab]") : null;
    if (!tab || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) { return; }
    var form = document.getElementById("live-filters");
    var field = form && form.querySelector("input[type=hidden][name='" + tab.getAttribute("data-live-tab") + "']");
    if (!field || !window.htmx) { return; }
    e.preventDefault();
    field.value = tab.getAttribute("data-value") || "";
    tab.closest("nav").querySelectorAll("a[data-live-tab]").forEach(function (a) {
      a.classList.toggle("active", a === tab);
      if (a === tab) { a.setAttribute("aria-current", "page"); } else { a.removeAttribute("aria-current"); }
    });
    send(form);
  });

  // Keep the sideways scroll position of wide tables (the monthly attendance sheet).
  var scrolls = {};
  document.addEventListener("htmx:beforeSwap", function (e) {
    scrolls = {};
    var target = e.detail && e.detail.target;
    if (target && target.querySelectorAll) {
      target.querySelectorAll("[data-keep-scroll][id]").forEach(function (box) { scrolls[box.id] = box.scrollLeft; });
    }
  });
  document.addEventListener("htmx:afterSwap", function () {
    showError(false);
    Object.keys(scrolls).forEach(function (id) {
      var box = document.getElementById(id);
      if (box) { box.scrollLeft = scrolls[id]; }
    });
    scrolls = {};
  });

  // --- Suggestions under a box (Collect fees, a student picker in a form) -------------------------
  function Suggest(input) {
    var pick = input.getAttribute("data-suggest-pick") === "go" ? "go" : "fill";
    var box = document.createElement("div");
    box.id = input.id + "-suggestions";
    box.className = "suggestions";
    box.hidden = true;
    var said = document.createElement("span");
    said.className = "visually-hidden";
    said.setAttribute("role", "status");
    said.setAttribute("aria-live", "polite");
    // The list opens under the box, over the page, so nothing on the page moves.
    var wrap = document.createElement("div"), focused = document.activeElement === input;
    wrap.className = "suggest-wrap";
    input.parentNode.insertBefore(wrap, input);
    wrap.appendChild(input);
    wrap.appendChild(box);
    wrap.appendChild(said);
    if (focused) { input.focus(); }
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", box.id);
    input.setAttribute("autocomplete", "off");

    var timer = null, request = null, active = -1;
    function options() { return Array.prototype.slice.call(box.querySelectorAll("[role=option]")); }
    function highlight(index) {
      active = index;
      options().forEach(function (opt, n) {
        var on = n === index;
        if (!opt.id) { opt.id = box.id + "-" + n; }
        opt.classList.toggle("is-active", on);
        opt.setAttribute("aria-selected", on ? "true" : "false");
        if (on) { input.setAttribute("aria-activedescendant", opt.id); opt.scrollIntoView({ block: "nearest" }); }
      });
      if (index < 0) { input.removeAttribute("aria-activedescendant"); }
    }
    function close() { box.hidden = true; input.setAttribute("aria-expanded", "false"); highlight(-1); }
    function open() { box.hidden = false; input.setAttribute("aria-expanded", options().length ? "true" : "false"); }
    function stop() { clearTimeout(timer); if (request) { request.abort(); request = null; } }

    function load() {
      var q = input.value.trim();
      stop();
      if (q.length < 2) { box.innerHTML = ""; close(); said.textContent = ""; return; }
      request = new AbortController();
      var url = input.getAttribute("data-suggest");
      url += (url.indexOf("?") < 0 ? "?" : "&") + "q=" + encodeURIComponent(q);
      // The same view as the full page (same permission and institute checks). A redirect (for example to the
      // sign-in page) is never followed here, so a suggestion request can never open anything.
      fetch(url, { headers: { "HX-Request": "true" }, credentials: "same-origin", redirect: "error", signal: request.signal })
        .then(function (r) { if (!r.ok) { throw new Error(String(r.status)); } return r.text(); })
        .then(function (html) {
          if (input.value.trim() !== q || document.activeElement !== input) { return; }
          box.innerHTML = html;
          highlight(-1);
          open();
          var count = box.querySelector("[data-count]");
          said.textContent = count ? count.getAttribute("data-count") : "";
        })
        .catch(function (err) { if (err.name !== "AbortError") { box.innerHTML = ""; close(); } });
    }

    function choose(opt) {
      stop();
      if (pick === "go") {
        var href = opt.getAttribute("data-href");
        if (href) { window.location.assign(href); }
        return;
      }
      input.value = opt.getAttribute("data-value");
      close();
      said.textContent = opt.getAttribute("data-chosen") || "";
      input.focus();
    }

    input.addEventListener("input", function (e) {
      if (e.isComposing) { return; }
      highlight(-1);  // a highlighted suggestion never survives more typing
      clearTimeout(timer);
      timer = setTimeout(load, TYPING_PAUSE);
    });
    input.addEventListener("keydown", function (e) {
      var opts = options();
      if (e.key === "ArrowDown" && opts.length) {
        e.preventDefault();
        if (box.hidden) { open(); }
        highlight(Math.min(active + 1, opts.length - 1));
      } else if (e.key === "ArrowUp" && opts.length && !box.hidden) {
        e.preventDefault();
        highlight(active - 1);  // above the first one: back to the box, nothing highlighted
      } else if (e.key === "Enter") {
        if (!box.hidden && active >= 0 && opts[active]) { e.preventDefault(); choose(opts[active]); }
        else { stop(); close(); }  // nothing highlighted: the form is sent as before
      } else if (e.key === "Escape" && !box.hidden) {
        e.preventDefault();
        close();
      }
    });
    input.addEventListener("blur", function () { stop(); close(); });
    box.addEventListener("mousedown", function (e) { e.preventDefault(); });  // keep the cursor in the box
    box.addEventListener("click", function (e) {
      var opt = e.target.closest("[role=option]");
      if (!opt || e.ctrlKey || e.metaKey || e.shiftKey) { return; }
      e.preventDefault();
      choose(opt);
    });
  }
  document.querySelectorAll("input[data-suggest][id]").forEach(Suggest);
})();
