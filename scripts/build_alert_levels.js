/* Builds data/alert_levels.json (or data/us/alert_levels.json): for every stock,
 * the decision (entry / watch / trap ...), fair value and the price levels the
 * alert job compares live prices against. Uses the same engines as the dashboard.
 *
 * Usage (repo root):  node scripts/build_alert_levels.js [us]
 */
"use strict";

const fs = require("fs");
const path = require("path");
const Valuation = require("../assets/valuation.js");
const Technical = require("../assets/technical.js");

const ROOT = path.join(__dirname, "..");
const US = process.argv[2] === "us";
const DIR = US ? "data/us" : "data";
const read = (p) => JSON.parse(fs.readFileSync(path.join(ROOT, p), "utf8"));
const exists = (p) => fs.existsSync(path.join(ROOT, p));

if (!exists(`${DIR}/market.json`)) { console.log(`no ${DIR}/market.json — skipped`); process.exit(0); }

if (US) {
  /* same assumptions make_us_page.py injects into us/index.html */
  Valuation.DEFAULTS.costOfEquity = 9;
  Valuation.DEFAULTS.terminalGrowth = 3;
  Valuation.DEFAULTS.growthCap = 20;
  Valuation.DEFAULTS.currency = "دولار";
}

const market = read(`${DIR}/market.json`);
const fin = exists(`${DIR}/fundamentals_index.json`) ? (read(`${DIR}/fundamentals_index.json`).stocks || {}) : {};
const tech = exists(`${DIR}/technical_index.json`) ? (read(`${DIR}/technical_index.json`).stocks || {}) : {};
const names = {};
if (exists(`${DIR}/companies.json`)) (read(`${DIR}/companies.json`).stocks || []).forEach((c) => { if (c.symbol && c.name) names[c.symbol] = c.name; });
if (!US && exists("data/official_indicators.json")) {
  const off = read("data/official_indicators.json");
  console.log("official indicators applied:", Valuation.applyOfficial(market.stocks, off.stocks, fin, off.asOf));
}
const ctx = Valuation.buildContext(market.stocks, fin);
const r2 = (x) => (typeof x === "number" && isFinite(x) ? Math.round(x * 100) / 100 : null);

const stocks = {};
const counts = {};
for (const s of market.stocks || []) {
  const v = Valuation.compute(s, fin[s.symbol] || null, ctx);
  const t = tech[s.symbol] || null;
  const d = Technical.decide(v, fin[s.symbol] || null, t);
  counts[d.key] = (counts[d.key] || 0) + 1;

  /* invalidation level needs the full analysis (not stored in the compact index) */
  let inv = null;
  const hf = `${DIR}/history/${s.symbol}.json`;
  if (exists(hf)) {
    const hist = Technical.withLivePrice(read(hf), s.stale ? null : s.price, (market.updated_at || "").slice(0, 10) || null);
    const a = Technical.analyze(hist, {});
    if (a) inv = a.invalidation;
  }

  stocks[s.symbol] = {
    name: names[s.symbol] || s.name, yahoo: s.yahoo_symbol || s.symbol,
    decision: d.key, decisionText: d.text,
    fair: v && v.base != null ? r2(v.base) : null,
    margin: v ? r2(v.margin) : null,
    signal: t ? t.signal : null,
    support: t ? t.support : null, resistance: t ? t.resistance : null,
    invalidation: r2(inv),
    price: r2(s.price),
  };
}

const out = { updated_at: new Date().toISOString(), market: US ? "us" : "tadawul", statistics: counts, stocks };
fs.writeFileSync(path.join(ROOT, `${DIR}/alert_levels.json`), JSON.stringify(out));
console.log("alert_levels:", JSON.stringify(counts));
