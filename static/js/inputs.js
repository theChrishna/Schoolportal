/*
 * Fixed-format boxes (docs/ui-guidelines.md, "Fixed-format boxes").
 *
 *   data-format="date"   the person types digits; the hyphens are added: 12122005 -> 12-12-2005.
 *                        A separator typed after a single digit pads it: "5-" -> "05-".
 *   data-format="phone"  digits only, at most 10: 9876543210. A pasted +91 or leading 0 is dropped.
 *
 * This only helps the typing. The server checks every value again (an impossible date such as 31-02-2007
 * still gets the normal error in plain words), and every page works without this script.
 * It listens in the capture phase of `document`, so a live filter (live.js) always sees the tidied value.
 */
(function () {
  "use strict";

  var SEPARATOR = /[-\/.]/;

  // "2005-12-12" (the ISO form, for example pasted) -> "12-12-2005" before formatting.
  function fromIso(raw) {
    var m = /^\s*(\d{4})[-\/.](\d{1,2})[-\/.](\d{1,2})\s*$/.exec(raw);
    return m ? m[3] + "-" + m[2] + "-" + m[1] : raw;
  }

  // Digits and separators in, DD-MM-YYYY (as far as it has been typed) out.
  // A hyphen is added only when more digits follow, or when the person typed a separator themselves.
  // `pad` is false while the person is deleting: "1|2-12-2005" -> Backspace must give "1-12-2005", not "01-12-2005",
  // or the box would be full again and the new digit could not be typed.
  function formatDate(raw, pad) {
    var parts = ["", "", ""], seps = [false, false], idx = 0, i, ch, out;
    raw = fromIso(raw);
    for (i = 0; i < raw.length; i++) {
      ch = raw.charAt(i);
      if (ch >= "0" && ch <= "9") {
        if (idx < 2 && parts[idx].length === 2) { seps[idx] = true; idx++; }
        if (idx === 2 && parts[2].length === 4) { continue; }
        parts[idx] += ch;
      } else if (SEPARATOR.test(ch) && idx < 2 && parts[idx].length > 0) {
        if (pad && parts[idx].length === 1) { parts[idx] = "0" + parts[idx]; }
        seps[idx] = true;  // typed by the person: kept, even before the next digit
        idx++;
      }
    }
    out = parts[0];
    if (seps[0]) { out += "-" + parts[1]; }
    if (seps[1]) { out += "-" + parts[2]; }
    return out;
  }

  function formatPhone(raw) {
    var digits = raw.replace(/\D/g, "");
    if (digits.length === 12 && digits.indexOf("91") === 0) { digits = digits.slice(2); }
    else if (digits.length === 11 && digits.charAt(0) === "0") { digits = digits.slice(1); }
    return digits.slice(0, 10);
  }

  var FORMATS = { date: formatDate, phone: formatPhone };

  // Where the cursor goes: after the same number of digits as before. A cursor that sat after a separator,
  // or at the very end, stays there.
  function cursorAfter(formatted, digitsBefore, afterSeparator, atEnd) {
    var seen = 0, pos = 0;
    if (atEnd) { return formatted.length; }
    while (pos < formatted.length && seen < digitsBefore) {
      if (/\d/.test(formatted.charAt(pos))) { seen++; }
      pos++;
    }
    if (afterSeparator && pos < formatted.length && !/\d/.test(formatted.charAt(pos))) { pos++; }
    return pos;
  }

  document.addEventListener("input", function (e) {
    var input = e.target, kind = input && input.getAttribute && input.getAttribute("data-format");
    if (!FORMATS[kind] || e.isComposing) { return; }
    var raw = input.value, start = input.selectionStart, before = raw.slice(0, start === null ? raw.length : start);
    var pad = !/^delete/.test(e.inputType || ""), formatted = FORMATS[kind](raw, pad);
    if (formatted === raw) { return; }
    input.value = formatted;
    if (document.activeElement === input) {
      try {
        var digits = before.replace(/\D/g, "").length;
        // "1|-12-2005" became "01-12-2005": the lone digit before the cursor was padded with a 0.
        if (pad && kind === "date" && start !== null && /(^|[-\/.])\d$/.test(before) && SEPARATOR.test(raw.charAt(start))) { digits++; }
        var pos = cursorAfter(formatted, digits, /[^\d]$/.test(before) && kind === "date", start === null || start >= raw.length);
        input.setSelectionRange(pos, pos);
      } catch (err) { /* some input types cannot place a cursor: the value is already right */ }
    }
  }, true);

  // For the Node test (apps/core/tests/inputs.test.js); the browser has no `module`.
  if (typeof module !== "undefined" && module.exports) { module.exports = { formatDate: formatDate, formatPhone: formatPhone }; }
})();
