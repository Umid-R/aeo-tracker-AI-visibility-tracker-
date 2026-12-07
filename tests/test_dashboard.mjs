// Weekly / monthly math in the dashboard (run with: node --test tests/test_dashboard.mjs)
// The functions are read straight out of dashboard/index.html, so this tests the real code.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../dashboard/index.html", import.meta.url), "utf8");
const cut = (from, to) => { const a = html.indexOf(from), b = html.indexOf(to, a); assert.ok(a >= 0 && b > a, from); return html.slice(a, b); };
const src = cut("function fmtDate", "function fmtPeriod") +
            cut("const UNIT = {", "function bucketInfo");
const lib = new Function("LANG", "locale", `${src}; return { bucketize, bucketLabel, bucketKey };`)("en", () => "en-US");

const daily = { dates: ["2026-11-30", "2026-12-01", "2026-12-02"], answers: [10, 20, 5],
                rates: { A: [0, 50, 100], B: [100, 0, 0] } };

test("weekly rate counts answers, it does not average daily rates", () => {
  const w = lib.bucketize(daily, "week");
  assert.equal(w.keys.length, 1);                   // Mon Nov 30 - Sun Dec 6
  assert.equal(w.answers[0], 35);
  assert.equal(w.rates.A[0].toFixed(1), "42.9");    // (0 + 10 + 5) / 35, not mean(0, 50, 100) = 50
  assert.equal(w.partial[0], true);                 // 3 of 7 days
});

test("monthly buckets split at the month boundary", () => {
  const m = lib.bucketize(daily, "month");
  assert.deepEqual(m.keys, ["2026-11", "2026-12"]);
  assert.equal(m.rates.A[1], 60);                   // (10 + 5) / 25
  assert.equal(m.rates.B[0], 100);
});

test("weeks start on Monday and labels cross months", () => {
  assert.equal(lib.bucketKey("2026-12-06", "week"), "2026-11-30");   // Sunday -> that week's Monday
  assert.equal(lib.bucketLabel("2026-11-30", "week"), "Nov 30–Dec 6");
  assert.equal(lib.bucketLabel("2026-12-07", "week"), "Dec 7–13");
});

test("a short quota-cut day is marked partial", () => {
  const d = lib.bucketize(daily, "day");
  assert.deepEqual(d.partial, [true, false, true]);   // 10 and 5 answers vs a full day of 20
});
