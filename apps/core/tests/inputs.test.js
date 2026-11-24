// The typing rules of static/js/inputs.js. Run: node apps/core/tests/inputs.test.js
// (The Django tests cover the widgets and the server-side checks; this covers the formatting itself.)
const assert = require("assert");
const path = require("path");
global.document = { addEventListener() {} };
const { formatDate, formatPhone } = require(path.join(__dirname, "../../../static/js/inputs.js"));

const dates = [
  // typed digits get their hyphens
  ["12122005", true, "12-12-2005"], ["1212", true, "12-12"], ["12", true, "12"], ["121", true, "12-1"],
  // a separator after a single digit pads it: "5-" -> "05-"
  ["5-", true, "05-"], ["5-8", true, "05-8"], ["5/8/2007", true, "05-08-2007"], ["5.8.2007", true, "05-08-2007"],
  // while deleting nothing is padded, so the box is not full again
  ["1-12-2005", false, "1-12-2005"], ["12-12-", false, "12-12-"],
  // other things are dropped
  ["abc12x12", true, "12-12"], ["--", true, ""], ["12-12-20051", true, "12-12-2005"], ["12122005999", true, "12-12-2005"],
  // an ISO date (pasted) is turned around; an impossible date is left for the server to explain
  ["2005-12-12", true, "12-12-2005"], ["31022007", true, "31-02-2007"],
];
for (const [raw, pad, want] of dates) assert.strictEqual(formatDate(raw, pad), want, `date ${JSON.stringify(raw)}`);

const phones = [["9876543210", "9876543210"], ["+91 98765-43210", "9876543210"], ["098765 43210", "9876543210"],
                ["98765432109", "9876543210"], ["98a", "98"], ["", ""]];
for (const [raw, want] of phones) assert.strictEqual(formatPhone(raw), want, `phone ${JSON.stringify(raw)}`);
console.log(`ok: ${dates.length} date cases, ${phones.length} phone cases`);
